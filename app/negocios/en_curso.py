"""El candado que impide emitir dos veces la misma venta a la vez.

La referencia externa ya evitaba el cobro doble: el segundo envío encuentra
el comprobante del primero y devuelve ese mismo. Eso funciona cuando los
dos intentos son **uno después del otro** —la cajera aprieta, no ve
respuesta, vuelve a apretar—, que es el caso normal.

No funciona cuando son **simultáneos**. Entre que se consulta si ya existe y
que se guarda el resultado pasan los dos a cuatro segundos que tarda firmar
y que SUNAT conteste. Dos peticiones que entran dentro de esa ventana
pasan las dos el control, las dos gastan un correlativo y las dos mandan su
comprobante. Al guardar, el índice único rechaza al segundo… cuando SUNAT
ya lo recibió.

El resultado sería lo peor que puede pasar acá: **un comprobante emitido y
aceptado que no está en el registro**. Invisible para el panel, ausente del
resumen diario, imposible de conciliar.

La solución es tomar el turno **antes** de gastar nada: se inserta la
referencia en esta tabla, y la unicidad decide. Quien pierde la carrera se
entera en milisegundos, sin haber consumido un número ni haber hablado con
SUNAT.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import DateTime, ForeignKey, Integer, String, UniqueConstraint, delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import ahora_peru_naive

# Cuánto puede durar un turno antes de darlo por abandonado.
#
# Si el proceso muere entre que toma el turno y que termina, la fila queda.
# Sin caducidad, esa venta no se podría reintentar nunca. Dos minutos es
# muy por encima de lo que tarda una emisión —de dos a cuatro segundos— y
# muy por debajo de lo que tarda alguien en volver a intentar.
MINUTOS_DE_VIDA = 2


class EmisionEnCurso(Base):
    """Una emisión que empezó y todavía no terminó."""

    __tablename__ = "emisiones_en_curso"
    __table_args__ = (UniqueConstraint("negocio_id", "referencia", name="uq_emision_en_curso"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    referencia: Mapped[str] = mapped_column(String(60))
    iniciada_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    intentos: Mapped[int] = mapped_column(Integer, default=1)


class EmisionDuplicada(Exception):
    """Ya hay una emisión en curso para esa misma venta."""


def tomar_turno(sesion: Session, negocio: Negocio, referencia: str | None) -> bool:
    """Intenta tomar el turno para emitir esa venta.

    Devuelve si lo consiguió. Sin referencia no hay nada que proteger —quien
    no la manda acepta que cada envío es una venta nueva— y se deja pasar.

    La decisión la toma la base, no este código: se intenta insertar y la
    restricción de unicidad resuelve el empate. Preguntar antes y escribir
    después dejaría exactamente la misma ventana que se quiere cerrar.
    """
    if not referencia:
        return True

    _soltar_abandonados(sesion, negocio, referencia)
    try:
        sesion.add(EmisionEnCurso(negocio_id=negocio.id, referencia=referencia))
        sesion.commit()
        return True
    except IntegrityError:
        sesion.rollback()
        return False


def soltar_turno(sesion: Session, negocio: Negocio, referencia: str | None) -> None:
    """Libera el turno, haya terminado bien o mal.

    Se llama siempre, incluso cuando la emisión falló: si el envío no llegó
    a SUNAT hay que poder reintentar esa misma venta enseguida.
    """
    if not referencia:
        return
    sesion.execute(
        delete(EmisionEnCurso).where(
            EmisionEnCurso.negocio_id == negocio.id,
            EmisionEnCurso.referencia == referencia,
        )
    )
    sesion.commit()


def _soltar_abandonados(sesion: Session, negocio: Negocio, referencia: str) -> None:
    """Quita el turno de una emisión que se quedó a medias hace rato."""
    vencido = ahora_peru_naive() - timedelta(minutes=MINUTOS_DE_VIDA)
    viejo = sesion.scalar(
        select(EmisionEnCurso).where(
            EmisionEnCurso.negocio_id == negocio.id,
            EmisionEnCurso.referencia == referencia,
            EmisionEnCurso.iniciada_en < vencido,
        )
    )
    if viejo is not None:
        sesion.delete(viejo)
        sesion.commit()


__all__ = [
    "MINUTOS_DE_VIDA",
    "EmisionDuplicada",
    "EmisionEnCurso",
    "soltar_turno",
    "tomar_turno",
]
