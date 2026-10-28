"""Una instalación emite en un solo ambiente: pruebas o producción.

Los comprobantes no guardan a qué SUNAT fueron. Una base que emitió en beta y
después pasa a producción mezcla comprobantes de prueba con reales: el
resumen diario podría informar a SUNAT boletas que nunca fueron una venta, y
el reintento podría mandarle a producción un pendiente de prueba. Está
prohibido usar comprobantes ficticios en producción, así que esto lo impide.

La primera emisión deja anotado el ambiente de la instalación. Desde ahí no
emite (ni arranca) en el otro: producción va en una instalación limpia, y las
pruebas, en otra. Beta y simulado son lo mismo para esto: los dos son
pruebas sin efecto legal.

Una instalación de antes de esto, con comprobantes y sin nada anotado, se
reconoce al arrancar con el ambiente que tiene configurado en ese momento.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.tributacion.domain.tiempo import ahora_peru_naive


class AmbienteDeEmision(Base):
    """Una sola fila: en qué ambiente emite esta instalación, y desde cuándo."""

    __tablename__ = "ambiente_de_emision"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ambiente: Mapped[str] = mapped_column(String(20))
    desde: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)


def es_produccion(ambiente: str | None) -> bool:
    return (ambiente or "").strip().lower() == "produccion"


def _nombre(ambiente: str | None) -> str:
    return "producción" if es_produccion(ambiente) else "pruebas (beta)"


def anotado(sesion: Session) -> AmbienteDeEmision | None:
    return sesion.get(AmbienteDeEmision, 1)


def anotar_si_falta(sesion: Session, ambiente: str) -> None:
    if anotado(sesion) is None:
        sesion.add(AmbienteDeEmision(id=1, ambiente=ambiente.strip().lower()))
        sesion.commit()


def reconocer(sesion: Session, ambiente: str) -> None:
    """Una instalación con comprobantes y nada anotado: se anota el ambiente actual."""
    from app.negocios.comprobantes import ComprobanteEmitido

    if anotado(sesion) is None and sesion.scalar(select(func.count(ComprobanteEmitido.id))):
        anotar_si_falta(sesion, ambiente)


def choque(sesion: Session, ambiente: str) -> str | None:
    """Por qué esta instalación no puede emitir en `ambiente`, o None si puede."""
    fila = anotado(sesion)
    if fila is None or es_produccion(fila.ambiente) == es_produccion(ambiente):
        return None
    if es_produccion(ambiente):
        return (
            f"Esta instalación emitió comprobantes de {_nombre(fila.ambiente)} desde el "
            f"{fila.desde:%d/%m/%Y}: no pasa a producción con comprobantes de prueba en su base, "
            "porque el resumen diario podría informarlos a SUNAT como ventas. Producción va en "
            "una instalación limpia (otra carpeta de datos)."
        )
    return (
        f"Esta instalación emite en producción desde el {fila.desde:%d/%m/%Y}: no se prueba "
        "en beta acá, porque los comprobantes de prueba quedarían mezclados con los reales. "
        "Las pruebas van en otra instalación."
    )


__all__ = [
    "AmbienteDeEmision",
    "anotado",
    "anotar_si_falta",
    "choque",
    "es_produccion",
    "reconocer",
]
