"""Alta de negocios, autenticación y reserva de correlativos."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.negocios.modelos import (
    CORRELATIVO_MAXIMO,
    TASA_IGV_GENERAL,
    Negocio,
    Segmento,
    Serie,
    generar_llave,
    huella,
)
from app.tributacion.domain.documentos import validar_serie_comprobante
from app.tributacion.domain.enums import TipoComprobante


class ErrorDeNegocio(Exception):
    """El negocio no existe, está inactivo o le falta configuración."""


class SerieAgotada(ErrorDeNegocio):
    """La serie llegó al último correlativo que admite SUNAT."""


class TasaInvalida(ErrorDeNegocio):
    """La tasa de IGV no es un porcentaje que SUNAT vaya a aceptar."""


def normalizar_tasa_igv(valor: object) -> Decimal:
    """Deja la tasa como un porcentaje de dos decimales, o falla.

    Entra "8", "8.0", Decimal("8") y sale siempre 8.00: en el XML el
    porcentaje es texto, y `8` y `8.00` son la misma tasa escrita de dos
    formas. Fijar el formato acá evita que el mismo negocio emita unos
    comprobantes con una y otros con otra.

    El cero queda fuera a propósito: una venta sin IGV no es "gravada al
    0%", es exonerada o inafecta, y eso se dice con la afectación del ítem
    (catálogo 07), no bajando la tasa.
    """
    try:
        tasa = Decimal(str(valor).strip())
    except (InvalidOperation, AttributeError) as error:
        raise TasaInvalida(f"La tasa de IGV no es un número: {valor!r}") from error
    if not tasa.is_finite() or tasa <= 0 or tasa > 100:
        raise TasaInvalida(
            f"Tasa de IGV fuera de rango: {tasa}. Es un porcentaje mayor que 0 y hasta 100 "
            "(la general del país es 18)."
        )
    return tasa.quantize(Decimal("0.01"))


@dataclass(frozen=True)
class NegocioCreado:
    """Alta de un negocio.

    La llave viaja en claro **una sola vez**, aquí. Después solo queda su
    huella en la base, así que si el negocio la pierde hay que rotarla.
    """

    negocio: Negocio
    llave: str


def crear_negocio(
    sesion: Session,
    *,
    ruc: str,
    razon_social: str,
    direccion: str,
    ubigeo: str,
    departamento: str,
    provincia: str,
    distrito: str,
    nombre_comercial: str | None = None,
    segmento: Segmento = Segmento.RESTAURANTE,
    codigo_establecimiento: str = "0000",
    tasa_igv: Decimal | str = TASA_IGV_GENERAL,
) -> NegocioCreado:
    """Da de alta un negocio y devuelve su llave de acceso."""
    if sesion.scalar(select(Negocio).where(Negocio.ruc == ruc)):
        raise ErrorDeNegocio(f"Ya existe un negocio con el RUC {ruc}")

    llave = generar_llave()
    negocio = Negocio(
        ruc=ruc,
        razon_social=razon_social,
        nombre_comercial=nombre_comercial,
        segmento=segmento.value,
        direccion=direccion,
        ubigeo=ubigeo,
        departamento=departamento,
        provincia=provincia,
        distrito=distrito,
        codigo_establecimiento=codigo_establecimiento,
        tasa_igv=normalizar_tasa_igv(tasa_igv),
        llave_huella=huella(llave),
    )
    # La huella autentica; la copia cifrada deja que MINAT le entregue al
    # dueño su caja ya conectada, sin que él pegue la llave a mano.
    negocio.llave = llave
    sesion.add(negocio)
    sesion.commit()
    sesion.refresh(negocio)
    return NegocioCreado(negocio=negocio, llave=llave)


def autenticar(sesion: Session, llave: str) -> Negocio:
    """Resuelve el negocio dueño de una llave.

    Se busca por huella: la llave en claro nunca se compara contra la base
    ni queda registrada en ningún log.
    """
    if not llave or not llave.strip():
        raise ErrorDeNegocio("Falta la llave de acceso")
    negocio = sesion.scalar(select(Negocio).where(Negocio.llave_huella == huella(llave.strip())))
    if negocio is None:
        raise ErrorDeNegocio("Llave de acceso inválida")
    if not negocio.activo:
        raise ErrorDeNegocio(f"El negocio {negocio.ruc} está desactivado")
    return negocio


def rotar_llave(sesion: Session, negocio: Negocio) -> str:
    """Le da al negocio una llave nueva y mata la anterior en el acto.

    Es lo que hay que hacer cuando una llave se filtró: quedó pegada en el
    navegador de un equipo que se vendió, se mandó por WhatsApp, se fue un
    empleado. No hay forma de "recuperar" la vieja porque de ella solo
    queda la huella; lo único posible es reemplazarla.

    Ojo con lo que implica, y por eso el panel lo avisa antes: **todas las
    cajas de ese negocio dejan de emitir** hasta que se les ponga la nueva.
    Rotar a mitad de un almuerzo deja al local sin facturar.
    """
    llave = generar_llave()
    negocio.llave_huella = huella(llave)
    negocio.llave = llave  # copia cifrada, para reconectar la caja del dueño
    sesion.commit()
    sesion.refresh(negocio)
    return llave


def asignar_interfaz(sesion: Session, negocio: Negocio, clave: str | None) -> str | None:
    """Enlaza (o desenlaza) un paquete de interfaz a un negocio.

    Es lo que hace que el dueño abra "su" sistema desde MINAT: la caja, la
    cocina y el salón que el equipo de MINAT diseñó, ya con el nombre de su
    local. `clave` vacía o None quita el enlace y el dueño deja de ver el
    sistema en su panel.
    """
    from app.negocios import interfaces

    limpia = (clave or "").strip() or None
    if limpia is not None and not interfaces.existe(limpia):
        raise ErrorDeNegocio(f"No existe una interfaz llamada {limpia!r} en el catálogo.")
    negocio.interfaz = limpia
    sesion.commit()
    sesion.refresh(negocio)
    return negocio.interfaz


def fijar_tasa_igv(sesion: Session, negocio: Negocio, tasa: Decimal | str) -> Decimal:
    """Cambia la tasa con la que emite un negocio, de aquí en adelante.

    No toca nada de lo ya emitido: cada comprobante guarda la tasa con la
    que se calculó, y reescribirla haría que un documento aceptado por
    SUNAT dejara de cuadrar con su propio XML.
    """
    negocio.tasa_igv = normalizar_tasa_igv(tasa)
    sesion.commit()
    sesion.refresh(negocio)
    return negocio.tasa_igv


def programar_tasa_igv(
    sesion: Session, negocio: Negocio, tasa: Decimal | str | None, desde: date | None
) -> None:
    """Deja una tasa que empieza a regir sola en una fecha; `None` la quita."""
    if tasa is None or desde is None:
        negocio.tasa_igv_programada = None
        negocio.tasa_igv_desde = None
    else:
        negocio.tasa_igv_programada = normalizar_tasa_igv(tasa)
        negocio.tasa_igv_desde = desde
    sesion.commit()
    sesion.refresh(negocio)


def reservar_correlativo(
    sesion: Session, negocio: Negocio, tipo: TipoComprobante, serie: str
) -> int:
    """Entrega el siguiente número de una serie, sin repetirlo jamás.

    Dos cajas cobrando al mismo tiempo es el escenario que rompe cualquier
    implementación ingenua (leer, sumar uno, guardar). Aquí el incremento y
    la lectura ocurren en **una sola sentencia**, así que la base serializa
    las llamadas y cada una recibe un número distinto.

    El número se considera consumido aunque después falle la emisión: es
    preferible un hueco en la numeración —que SUNAT admite— a un duplicado,
    que rechaza.
    """
    serie_normalizada = validar_serie_comprobante(tipo, serie)

    reservado = _incrementar(sesion, negocio.id, tipo.value, serie_normalizada)
    if reservado is None:
        reservado = _crear_serie(sesion, negocio.id, tipo.value, serie_normalizada)

    if reservado > CORRELATIVO_MAXIMO:
        sesion.rollback()
        raise SerieAgotada(
            f"La serie {serie_normalizada} llegó a {CORRELATIVO_MAXIMO}, "
            "el máximo que admite SUNAT. Abre una serie nueva."
        )
    sesion.commit()
    return reservado


def _incrementar(sesion: Session, negocio_id: int, tipo: str, serie: str) -> int | None:
    """UPDATE atómico. Devuelve el número reservado, o None si no hay serie."""
    sentencia = text(
        "UPDATE series SET ultimo_numero = ultimo_numero + 1 "
        "WHERE negocio_id = :negocio AND tipo = :tipo AND serie = :serie "
        "RETURNING ultimo_numero"
    )
    fila = sesion.execute(sentencia, {"negocio": negocio_id, "tipo": tipo, "serie": serie}).first()
    return fila[0] if fila else None


def _crear_serie(sesion: Session, negocio_id: int, tipo: str, serie: str) -> int:
    """Abre la serie en el primer comprobante.

    Si dos peticiones intentan abrirla a la vez, la restricción de unicidad
    deja pasar solo a una; la otra reintenta el incremento y sigue.
    """
    try:
        sesion.add(Serie(negocio_id=negocio_id, tipo=tipo, serie=serie, ultimo_numero=1))
        sesion.flush()
        return 1
    except IntegrityError:
        sesion.rollback()
        reservado = _incrementar(sesion, negocio_id, tipo, serie)
        if reservado is None:  # pragma: no cover - la serie existe sí o sí
            raise ErrorDeNegocio(f"No se pudo reservar un número en {serie}") from None
        return reservado


def ultimo_correlativo(sesion: Session, negocio: Negocio, tipo: TipoComprobante, serie: str) -> int:
    """Último número entregado. Cero si la serie aún no se usó."""
    fila = sesion.scalar(
        select(Serie.ultimo_numero).where(
            Serie.negocio_id == negocio.id,
            Serie.tipo == tipo.value,
            Serie.serie == serie.upper(),
        )
    )
    return fila or 0


def fijar_correlativo(
    sesion: Session, negocio: Negocio, tipo: TipoComprobante, serie: str, ultimo: int
) -> None:
    """Coloca la serie en un número dado.

    Sirve para migrar un negocio que venía de otro proveedor: si allá quedó
    en la 247, aquí se fija 247 y MINAT sigue desde la 248.
    """
    if ultimo < 0 or ultimo > CORRELATIVO_MAXIMO:
        raise ErrorDeNegocio(f"Correlativo fuera de rango: {ultimo}")
    serie_normalizada = validar_serie_comprobante(tipo, serie)
    existente = sesion.scalar(
        select(Serie).where(
            Serie.negocio_id == negocio.id,
            Serie.tipo == tipo.value,
            Serie.serie == serie_normalizada,
        )
    )
    if existente is None:
        sesion.add(
            Serie(
                negocio_id=negocio.id,
                tipo=tipo.value,
                serie=serie_normalizada,
                ultimo_numero=ultimo,
            )
        )
    else:
        existente.ultimo_numero = ultimo
    sesion.commit()


__all__ = [
    "ErrorDeNegocio",
    "NegocioCreado",
    "SerieAgotada",
    "TasaInvalida",
    "autenticar",
    "crear_negocio",
    "fijar_correlativo",
    "fijar_tasa_igv",
    "normalizar_tasa_igv",
    "programar_tasa_igv",
    "reservar_correlativo",
    "rotar_llave",
    "ultimo_correlativo",
]
