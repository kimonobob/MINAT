"""Quién se está ocupando de cada alerta, y hasta cuándo se puede posponer.

Las alertas de MINAT no son filas: son **reglas** que se evalúan cada vez que
alguien abre la bandeja. Eso es lo que hace que sean confiables —no hay forma
de que digan algo distinto de lo que dice la base— y es también lo que
obligó a pensar bien esta parte.

**Por qué no existe «resolver».** Una alerta derivada no se resuelve
marcándola: se resuelve arreglando el hecho. Si se pudiera tachar «12
boletas del martes sin informar» mientras siguen sin informarse, la bandeja
diría que no hay nada que hacer y las boletas seguirían venciendo. Un panel
que puede mentir sobre una infracción no sirve para nada.

Lo que sí hace falta y sí se guarda son dos cosas distintas:

- **Asignar.** Quién se está ocupando. No cambia el hecho, y por eso se
  puede guardar sin mentir. Con veinte negocios es lo que evita que dos
  personas llamen al mismo cliente y nadie llame al otro.

- **Posponer.** «Ya llamé, lo hacen el lunes: no me lo muestres hasta
  entonces.» Lleva fecha obligatoria y motivo, y cuando llega la fecha la
  alerta vuelve sola. Es un silencio con vencimiento, no un borrado.

Y la propiedad que hace que todo esto sea honesto: cuando el hecho deja de
ser cierto, la alerta desaparece por su cuenta, se hubiera anotado o no.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import ahora_peru_naive, fecha_emision_peru

MAXIMO_NOTA = 500
MAXIMO_NOMBRE = 120


class ErrorDeAtencion(Exception):
    """Lo que se pidió anotar no se puede anotar tal como vino."""


class AtencionAlerta(Base):
    """Lo que una persona anotó sobre una alerta concreta de un negocio.

    La clave es `tipo:referencia`, que es lo que identifica a la alerta entre
    evaluaciones: «el resumen del 2026-08-20 de este negocio» sigue siendo la
    misma alerta mañana, aunque el objeto se haya construido de nuevo.
    """

    __tablename__ = "atencion_alertas"
    __table_args__ = (UniqueConstraint("negocio_id", "clave", name="uq_atencion_negocio_clave"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    clave: Mapped[str] = mapped_column(String(120), index=True)

    asignado_a: Mapped[str | None] = mapped_column(String(MAXIMO_NOMBRE), default=None)
    nota: Mapped[str | None] = mapped_column(Text, default=None)

    # Hasta qué día no molesta. Pasada esa fecha vuelve sola: por eso es una
    # fecha y no una casilla.
    pospuesta_hasta: Mapped[date | None] = mapped_column(Date, default=None)

    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    actualizado_por: Mapped[str | None] = mapped_column(String(MAXIMO_NOMBRE), default=None)
    veces: Mapped[int] = mapped_column(Integer, default=0)

    def silenciada(self, hoy: date) -> bool:
        return self.pospuesta_hasta is not None and hoy < self.pospuesta_hasta

    def como_dict(self, hoy: date) -> dict:
        return {
            "asignado_a": self.asignado_a,
            "nota": self.nota,
            "pospuesta_hasta": (self.pospuesta_hasta.isoformat() if self.pospuesta_hasta else None),
            "silenciada": self.silenciada(hoy),
            "actualizado_en": self.actualizado_en.isoformat(),
            "actualizado_por": self.actualizado_por,
            "veces": self.veces,
        }


@dataclass(frozen=True)
class Anotacion:
    """Lo que llega desde el panel. Los campos que no vienen no se tocan."""

    asignado_a: str | None = None
    nota: str | None = None
    pospuesta_hasta: date | None = None
    # Distingue «no lo mandaron» de «lo mandaron vacío para borrarlo»: sin
    # esto no habría forma de desasignar ni de reactivar una pospuesta.
    campos: frozenset[str] = frozenset()


def por_clave(sesion: Session, negocio: Negocio) -> dict[str, AtencionAlerta]:
    """Todo lo anotado sobre ese negocio, listo para cruzar con las alertas."""
    filas = sesion.scalars(
        select(AtencionAlerta).where(AtencionAlerta.negocio_id == negocio.id)
    ).all()
    return {fila.clave: fila for fila in filas}


def anotar(
    sesion: Session,
    negocio: Negocio,
    clave: str,
    anotacion: Anotacion,
    por: str | None = None,
) -> AtencionAlerta:
    """Guarda lo que alguien decidió sobre una alerta.

    Posponer exige fecha futura y motivo. No es burocracia: una alerta
    silenciada sin decir por qué es indistinguible de una alerta perdida, y
    el que la encuentre dentro de un mes no va a saber si ya se atendió.
    """
    clave = (clave or "").strip()
    if not clave:
        raise ErrorDeAtencion("Falta decir de qué alerta se trata.")
    if len(clave) > 120:
        raise ErrorDeAtencion("Esa alerta no existe.")

    hoy = fecha_emision_peru()
    if "pospuesta_hasta" in anotacion.campos and anotacion.pospuesta_hasta is not None:
        if anotacion.pospuesta_hasta <= hoy:
            raise ErrorDeAtencion(
                "Posponer es hasta una fecha futura. Para que vuelva ahora, reactívala."
            )
        nota_nueva = anotacion.nota if "nota" in anotacion.campos else None
        if not (nota_nueva or "").strip():
            existente = _buscar(sesion, negocio, clave)
            if not (existente and (existente.nota or "").strip()):
                raise ErrorDeAtencion(
                    "Para posponer una alerta hay que decir por qué: dentro de un mes "
                    "nadie va a recordar si se atendió o se perdió."
                )

    fila = _buscar(sesion, negocio, clave)
    if fila is None:
        fila = AtencionAlerta(negocio_id=negocio.id, clave=clave)
        sesion.add(fila)

    if "asignado_a" in anotacion.campos:
        fila.asignado_a = _recortar(anotacion.asignado_a, MAXIMO_NOMBRE)
    if "nota" in anotacion.campos:
        fila.nota = _recortar(anotacion.nota, MAXIMO_NOTA)
    if "pospuesta_hasta" in anotacion.campos:
        fila.pospuesta_hasta = anotacion.pospuesta_hasta

    fila.actualizado_en = ahora_peru_naive()
    fila.actualizado_por = _recortar(por, MAXIMO_NOMBRE)
    fila.veces = (fila.veces or 0) + 1
    sesion.commit()
    sesion.refresh(fila)
    return fila


def olvidar(sesion: Session, negocio: Negocio, clave: str) -> bool:
    """Borra la anotación. La alerta sigue existiendo si el hecho sigue ahí."""
    fila = _buscar(sesion, negocio, clave)
    if fila is None:
        return False
    sesion.delete(fila)
    sesion.commit()
    return True


def limpiar_huerfanas(sesion: Session, negocio: Negocio, vigentes: set[str]) -> int:
    """Suelta las anotaciones de alertas que ya no existen.

    Cuando el hecho se arregla, la alerta desaparece y su anotación queda
    apuntando a nada. Dejarla no rompe nada —nunca se muestra— pero si el
    mismo problema vuelve dentro de tres meses reaparecería asignada a
    alguien que ya no se acuerda, o silenciada por un motivo viejo.
    """
    sobrantes = [
        fila for clave, fila in por_clave(sesion, negocio).items() if clave not in vigentes
    ]
    for fila in sobrantes:
        sesion.delete(fila)
    if sobrantes:
        sesion.commit()
    return len(sobrantes)


def _buscar(sesion: Session, negocio: Negocio, clave: str) -> AtencionAlerta | None:
    return sesion.scalar(
        select(AtencionAlerta).where(
            AtencionAlerta.negocio_id == negocio.id, AtencionAlerta.clave == clave
        )
    )


def _recortar(valor: str | None, tope: int) -> str | None:
    limpio = (valor or "").strip()
    return limpio[:tope] or None


__all__ = [
    "Anotacion",
    "AtencionAlerta",
    "ErrorDeAtencion",
    "anotar",
    "limpiar_huerfanas",
    "olvidar",
    "por_clave",
]
