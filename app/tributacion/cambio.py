"""El tipo de cambio del día, para las facturas en dólares.

Una factura en moneda extranjera no está completa con el importe en dólares.
SUNAT necesita saber a cuánto se convirtió, porque la renta y el IGV se
determinan en soles: sin el tipo de cambio, el comprobante dice cuánto se
cobró pero no cuánto se tributó.

Tres decisiones que definen cómo se comporta:

1. **Se usa el tipo de cambio VENTA.** Para una venta se aplica el promedio
   ponderado venta publicado en la fecha de la operación. El de compra se
   guarda igual —viene en la misma respuesta y no cuesta— pero no es el que
   va al comprobante.

2. **Lo consultado se guarda para siempre.** El tipo de cambio de un día
   pasado no cambia nunca. Es la única cosa en MINAT que se puede guardar
   sin fecha de caducidad, y por eso se hace: el proveedor se consulta una
   vez por día de calendario y nunca más.

3. **Sábados, domingos y feriados no tienen publicación.** No es un fallo
   del servicio: sencillamente no se publicó. La regla es usar la última
   publicación anterior, así que se camina hacia atrás hasta encontrarla —
   y queda constancia de qué día se terminó usando.

Si no hay proveedor configurado o no responde, la caja puede mandar el tipo
de cambio en la solicitud. Lo que MINAT no hace nunca es inventarse uno: una
factura en dólares con un tipo de cambio adivinado declara mal el IGV.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

import httpx
from sqlalchemy import Date, DateTime, String
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import settings
from app.core.database import Base
from app.core.registro import obtener
from app.tributacion.domain.money import a_decimal
from app.tributacion.domain.tiempo import ahora_peru_naive

registro = obtener("cambio")

TIEMPO_LIMITE = 8.0

# Cuántos días se retrocede buscando la última publicación. Con feriados
# largos —Fiestas Patrias pegadas a un fin de semana— se llega a cuatro o
# cinco días sin publicar; diez deja margen y sigue siendo un tope.
DIAS_HACIA_ATRAS = 10

# SUNAT expresa el tipo de cambio con tres decimales.
PRECISION = Decimal("0.001")


class ErrorDeTipoCambio(Exception):
    """No se pudo saber el tipo de cambio. Nunca se sustituye por uno inventado."""


@dataclass(frozen=True)
class TipoCambio:
    """El tipo de cambio publicado un día, y de qué día es realmente.

    `fecha_publicacion` puede no ser la fecha pedida: si se emitió un domingo,
    el que rige es el del viernes. Esa diferencia se guarda porque es lo que
    hay que poder explicar si alguien pregunta.
    """

    fecha_solicitada: date
    fecha_publicacion: date
    compra: Decimal
    venta: Decimal

    @property
    def es_de_otro_dia(self) -> bool:
        return self.fecha_publicacion != self.fecha_solicitada


class TipoCambioPublicado(Base):
    """Lo ya consultado. Un tipo de cambio pasado no cambia: se guarda y punto."""

    __tablename__ = "tipos_de_cambio"

    fecha: Mapped[date] = mapped_column(Date, primary_key=True)
    compra: Mapped[str] = mapped_column(String(16))
    venta: Mapped[str] = mapped_column(String(16))

    # De qué día es realmente el valor. Casi siempre es `fecha`; en un
    # domingo es el viernes anterior. Se guarda para no volver a preguntar
    # por cada domingo, y para poder explicar después de dónde salió.
    publicado_el: Mapped[date] = mapped_column(Date)
    obtenido_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)


def hay_proveedor() -> bool:
    return bool(settings.MINAT_TIPO_CAMBIO_API_URL)


def consultar(sesion: Session, fecha: date) -> TipoCambio:
    """El tipo de cambio que rige para una emisión de esa fecha.

    Levanta `ErrorDeTipoCambio` si no se puede saber. Quien llama decide qué
    hacer con eso; lo que no puede hacer es continuar sin el dato.
    """
    if fecha > ahora_peru_naive().date():
        raise ErrorDeTipoCambio(
            f"El {fecha.isoformat()} todavía no ha llegado: no hay tipo de cambio publicado."
        )

    # Día por día hacia atrás, y en cada uno primero la base y después el
    # proveedor. El orden importa: mirar toda la caché antes de preguntar
    # devolvía el viernes cuando el miércoles sí tenía publicación propia y
    # solo faltaba consultarla.
    for salto in range(DIAS_HACIA_ATRAS + 1):
        dia = fecha - timedelta(days=salto)

        guardado = sesion.get(TipoCambioPublicado, dia)
        if guardado is not None:
            return TipoCambio(
                fecha_solicitada=fecha,
                fecha_publicacion=guardado.publicado_el or dia,
                compra=a_decimal(guardado.compra),
                venta=a_decimal(guardado.venta),
            )

        if not hay_proveedor():
            continue

        publicado = _preguntar_al_proveedor(dia)
        if publicado is None:
            # Fin de semana o feriado: no hubo publicación. Se sigue atrás.
            continue

        _guardar(sesion, dia, publicado, publicado_el=dia)
        if dia != fecha:
            # Se anota también bajo la fecha pedida, diciendo de qué día
            # salió. Sin esto, cada boleta de un domingo volvería a
            # preguntar por el domingo y por el sábado antes de llegar acá.
            _guardar(sesion, fecha, publicado, publicado_el=dia)
        return TipoCambio(
            fecha_solicitada=fecha,
            fecha_publicacion=dia,
            compra=publicado[0],
            venta=publicado[1],
        )

    if not hay_proveedor():
        raise ErrorDeTipoCambio(
            "No hay servicio de tipo de cambio configurado. Manda `tipo_cambio` en la "
            "solicitud, o pon MINAT_TIPO_CAMBIO_API_URL en el .env."
        )
    raise ErrorDeTipoCambio(
        f"No hay tipo de cambio publicado para el {fecha.isoformat()} ni en los "
        f"{DIAS_HACIA_ATRAS} días anteriores. Manda `tipo_cambio` en la solicitud."
    )


def registrar_a_mano(
    sesion: Session, fecha: date, venta: Decimal, compra: Decimal | None = None
) -> None:
    """Guarda un tipo de cambio que llegó por fuera del proveedor.

    Sirve para dos cosas: cargar a mano el día que el servicio esté caído, y
    que el valor que mandó la caja quede guardado en vez de perderse — la
    siguiente factura del mismo día usa el mismo, que es lo correcto.
    """
    _guardar(sesion, fecha, (compra if compra is not None else venta, venta))


def _preguntar_al_proveedor(dia: date) -> tuple[Decimal, Decimal] | None:
    """Los dos valores del día, o None si ese día no hubo publicación."""
    plantilla = settings.MINAT_TIPO_CAMBIO_API_URL
    if "{fecha}" in plantilla:
        url = plantilla.replace("{fecha}", dia.isoformat())
    else:
        url = plantilla.rstrip("/") + "?date=" + dia.isoformat()

    cabeceras = {"Accept": "application/json"}
    token = settings.MINAT_TIPO_CAMBIO_API_TOKEN or settings.MINAT_RUC_API_TOKEN
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"

    try:
        respuesta = httpx.get(url, headers=cabeceras, timeout=TIEMPO_LIMITE)
    except httpx.HTTPError as error:
        registro.warning("El servicio de tipo de cambio no respondió: %s", error)
        raise ErrorDeTipoCambio(
            "El servicio de tipo de cambio no respondió. Manda `tipo_cambio` en la solicitud."
        ) from error

    # Un día sin publicación se ve como un 404, y no es un error: es un
    # domingo. Se distingue de un token rechazado, que sí lo es.
    if respuesta.status_code == 404:
        return None
    if respuesta.status_code in (401, 403):
        raise ErrorDeTipoCambio(
            "El servicio de tipo de cambio rechazó el token. Revisa MINAT_TIPO_CAMBIO_API_TOKEN."
        )
    if respuesta.status_code >= 400:
        raise ErrorDeTipoCambio(f"El servicio de tipo de cambio respondió {respuesta.status_code}.")

    try:
        return _interpretar(respuesta.json())
    except (ValueError, KeyError, TypeError, InvalidOperation) as error:
        registro.warning("Respuesta inesperada del tipo de cambio: %s", error)
        raise ErrorDeTipoCambio("El servicio devolvió algo que no se pudo leer.") from error


# Cada proveedor nombra los campos a su manera; se aceptan los habituales
# para que cambiar de servicio no obligue a tocar este archivo.
_ALIAS_COMPRA = ("precio_compra", "compra", "buy_price", "purchase_price", "buy")
_ALIAS_VENTA = ("precio_venta", "venta", "sell_price", "sale_price", "sell")


def _interpretar(cuerpo: object) -> tuple[Decimal, Decimal] | None:
    # Algunos proveedores devuelven una lista aunque se pida un solo día; se
    # toma el primero, que es el de la fecha pedida.
    if isinstance(cuerpo, list):
        if not cuerpo:
            return None
        cuerpo = cuerpo[0]
    if not isinstance(cuerpo, dict):
        raise ValueError("la respuesta no es un objeto")
    datos = cuerpo.get("data") if isinstance(cuerpo.get("data"), dict) else cuerpo

    venta = _primero(datos, _ALIAS_VENTA)
    if venta is None:
        raise ValueError("la respuesta no trae el tipo de cambio venta")
    compra = _primero(datos, _ALIAS_COMPRA)
    return (compra if compra is not None else venta, venta)


def _primero(datos: dict, nombres: tuple[str, ...]) -> Decimal | None:
    for nombre in nombres:
        valor = datos.get(nombre)
        if valor not in (None, "", 0):
            # `str` primero: si el proveedor mandó un número JSON, pasar por
            # texto es lo que evita arrastrar el error binario al comprobante.
            return a_decimal(str(valor)).quantize(PRECISION)
    return None


def _guardar(
    sesion: Session,
    dia: date,
    valores: tuple[Decimal, Decimal],
    publicado_el: date | None = None,
) -> None:
    compra, venta = valores
    fila = sesion.get(TipoCambioPublicado, dia)
    if fila is None:
        sesion.add(
            TipoCambioPublicado(
                fecha=dia,
                compra=str(compra),
                venta=str(venta),
                publicado_el=publicado_el or dia,
            )
        )
    else:
        fila.compra, fila.venta = str(compra), str(venta)
        fila.publicado_el = publicado_el or dia
        fila.obtenido_en = ahora_peru_naive()
    sesion.commit()


__all__ = [
    "ErrorDeTipoCambio",
    "TipoCambio",
    "TipoCambioPublicado",
    "consultar",
    "hay_proveedor",
    "registrar_a_mano",
]
