"""Alta de negocios, autenticación y reserva de correlativos."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.negocios.modelos import (
    CORRELATIVO_MAXIMO,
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
        llave_huella=huella(llave),
    )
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
    "autenticar",
    "crear_negocio",
    "fijar_correlativo",
    "reservar_correlativo",
    "ultimo_correlativo",
]
