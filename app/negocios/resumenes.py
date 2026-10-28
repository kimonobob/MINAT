"""Los resúmenes diarios que cada negocio envió, y su correlativo.

Existe por un defecto que apareció probando contra beta: el correlativo del
resumen venía en la petición, así que dos resúmenes distintos del mismo día
salieron con el mismo identificador (RC-20260824-1). Es el mismo error que
dejar que la caja elija el número de la boleta, y MINAT ya decidió no
hacerlo: el emisor, el número y la fecha los pone el sistema.

El correlativo es por (negocio, día de generación) y empieza en 1, según el
formato del identificador: RC-[YYYYMMDD]-[1..99999].
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, UniqueConstraint, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.resumen import CORRELATIVO_MAXIMO_RESUMEN
from app.tributacion.domain.tiempo import ahora_peru_naive

# Reintentos por si dos cierres de caja piden correlativo a la vez. Son
# pocos: el resumen se envía una vez al día, no una vez por venta.
INTENTOS_CORRELATIVO = 5


class ErrorDeResumen(Exception):
    """No se pudo reservar o registrar el resumen."""


class ResumenEnviado(Base):
    """Un resumen diario que salió hacia SUNAT.

    Se guarda al enviarlo, no al aceptarlo: si SUNAT contesta tarde o no
    contesta, el correlativo ya está gastado y el rastro tiene que existir.
    """

    __tablename__ = "resumenes"
    __table_args__ = (
        UniqueConstraint(
            "negocio_id", "fecha_generacion", "correlativo", name="uq_resumen_por_dia"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)

    # El día que se generó el resumen: es el que va en el identificador.
    fecha_generacion: Mapped[date] = mapped_column(Date, index=True)
    # El día cuyas boletas informa. Puede ser anterior: hay siete de plazo.
    fecha_referencia: Mapped[date] = mapped_column(Date, index=True)
    correlativo: Mapped[int] = mapped_column(Integer)

    identificador: Mapped[str] = mapped_column(String(20))
    ticket: Mapped[str | None] = mapped_column(String(30), index=True, default=None)
    comprobantes: Mapped[int] = mapped_column(Integer, default=0)

    estado: Mapped[str] = mapped_column(String(20), default="enviado", index=True)
    codigo_sunat: Mapped[str | None] = mapped_column(String(10), default=None)
    descripcion_sunat: Mapped[str | None] = mapped_column(String(500), default=None)

    enviado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)

    negocio: Mapped[Negocio] = relationship()

    def como_dict(self) -> dict:
        return {
            "identificador": self.identificador,
            "fecha_generacion": self.fecha_generacion.isoformat(),
            "fecha_referencia": self.fecha_referencia.isoformat(),
            "ticket": self.ticket,
            "comprobantes": self.comprobantes,
            "estado": self.estado,
            "codigo_sunat": self.codigo_sunat,
            "descripcion_sunat": self.descripcion_sunat,
            "enviado_en": self.enviado_en.isoformat(),
        }


def siguiente_correlativo(sesion: Session, negocio: Negocio, generacion: date) -> int:
    """El número que le toca al próximo resumen de ese día."""
    ultimo = sesion.scalar(
        select(func.max(ResumenEnviado.correlativo)).where(
            ResumenEnviado.negocio_id == negocio.id,
            ResumenEnviado.fecha_generacion == generacion,
        )
    )
    return (ultimo or 0) + 1


def registrar_envio(
    sesion: Session,
    negocio: Negocio,
    *,
    generacion: date,
    referencia: date,
    comprobantes: int,
) -> ResumenEnviado:
    """Reserva el correlativo del día y deja el resumen anotado como enviado.

    La restricción de unicidad es la que decide: si dos cierres piden el
    mismo número a la vez, uno de los dos falla al insertar y reintenta con
    el siguiente. Preferimos ese reintento a un identificador repetido.
    """
    for _ in range(INTENTOS_CORRELATIVO):
        correlativo = siguiente_correlativo(sesion, negocio, generacion)
        if correlativo > CORRELATIVO_MAXIMO_RESUMEN:
            raise ErrorDeResumen(
                f"El negocio {negocio.ruc} ya envió {CORRELATIVO_MAXIMO_RESUMEN} "
                f"resúmenes el {generacion.isoformat()}"
            )
        fila = ResumenEnviado(
            negocio_id=negocio.id,
            fecha_generacion=generacion,
            fecha_referencia=referencia,
            correlativo=correlativo,
            identificador=f"RC-{generacion:%Y%m%d}-{correlativo}",
            comprobantes=comprobantes,
        )
        sesion.add(fila)
        try:
            sesion.flush()
        except IntegrityError:
            sesion.rollback()
            continue
        return fila
    raise ErrorDeResumen("No se pudo reservar el correlativo del resumen")


def anotar_ticket(sesion: Session, fila: ResumenEnviado, ticket: str) -> None:
    fila.ticket = ticket
    sesion.add(fila)


def resumen_del_ticket(sesion: Session, negocio: Negocio, ticket: str) -> ResumenEnviado | None:
    """El resumen de ESTE negocio que viajó con ese ticket, si hay uno."""
    return sesion.scalar(
        select(ResumenEnviado).where(
            ResumenEnviado.negocio_id == negocio.id,
            ResumenEnviado.ticket == ticket,
        )
    )


def cerrar_resumen(
    sesion: Session,
    negocio: Negocio,
    ticket: str,
    *,
    aceptado: bool,
    codigo: str | None,
    descripcion: str | None,
) -> ResumenEnviado | None:
    """Anota lo que SUNAT respondió al ticket."""
    fila = sesion.scalar(
        select(ResumenEnviado).where(
            ResumenEnviado.negocio_id == negocio.id,
            ResumenEnviado.ticket == ticket,
        )
    )
    if fila is None:
        return None
    fila.estado = "aceptado" if aceptado else "rechazado"
    fila.codigo_sunat = codigo
    fila.descripcion_sunat = (descripcion or "")[:500] or None
    sesion.add(fila)
    return fila


def listar_resumenes(sesion: Session, negocio: Negocio, limite: int = 60) -> list[ResumenEnviado]:
    return list(
        sesion.scalars(
            select(ResumenEnviado)
            .where(ResumenEnviado.negocio_id == negocio.id)
            .order_by(ResumenEnviado.fecha_generacion.desc(), ResumenEnviado.correlativo.desc())
            .limit(limite)
        ).all()
    )


__all__ = [
    "ErrorDeResumen",
    "ResumenEnviado",
    "anotar_ticket",
    "cerrar_resumen",
    "listar_resumenes",
    "registrar_envio",
    "resumen_del_ticket",
    "siguiente_correlativo",
]
