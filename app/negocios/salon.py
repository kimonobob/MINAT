"""El salón del local: lo que comparten la caja, el mozo y la cocina.

Hasta el 28/10/2026 el POS sincronizaba sus equipos por Supabase, en
internet, con una clave que viajaba dentro de la página y reglas que dejaban
leer y escribir a cualquiera que la tuviera. Ahora lo guarda MINAT, en la PC
del local: funciona sin internet, y solo entran los equipos que el dueño
enlazó.

Un equipo (una tablet, el monitor de cocina, la caja) se enlaza una vez con
un código de un solo uso que da la consola y vence a los 15 minutos. Desde
ahí se identifica con su llave propia, que solo sirve para esto: no emite
comprobantes ni entra a la consola. Si una tablet se pierde, se le quita el
permiso desde la consola y su llave deja de servir en el acto.

El estado es el mismo que guardaba Supabase: una fila por sede con todo
adentro (mesas, pedidos, ventas del día) y un número de revisión. Quien
guarda con una revisión vieja no pisa nada: recibe "conflicto", relee y
vuelve a intentar. La comparación y el guardado van en un solo UPDATE, así
que dos equipos que guardan a la vez no pueden ganar los dos.
"""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.negocios.modelos import Negocio, huella
from app.tributacion.domain.tiempo import ahora_peru_naive

MINUTOS_DEL_CODIGO = 15
# Sin I, O, 0 ni 1: se dicta en voz alta y se escribe en una tablet.
_ALFABETO = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_LARGO_DEL_CODIGO = 8

# El estado de un restaurante pesa unos pocos KB; 5 MB es para que nunca moleste
# y que nadie pueda llenar el disco con un solo pedido.
MAXIMO_DATOS = 5 * 1024 * 1024

SEDE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")
PANTALLA = re.compile(r"^[a-z]{1,20}$")

# Las marcas de presencia de más de un día no le sirven a nadie.
HORAS_DE_PRESENCIA = 24

# El reloj de MINAT es la hora de Perú sin zona; hacia el POS sale con ella,
# para que el navegador no la confunda con la suya.
ZONA_PERU = "-05:00"


class ErrorDeSalon(Exception):
    """Algo que el equipo pidió y no se puede hacer."""


class EquipoDelLocal(Base):
    """Una tablet, un monitor o una caja que puede leer y escribir el salón."""

    __tablename__ = "equipos_del_local"

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    nombre: Mapped[str] = mapped_column(String(60))
    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)

    # Mientras espera que lo enlacen: la huella del código y hasta cuándo vale.
    codigo_huella: Mapped[str | None] = mapped_column(String(64), default=None, index=True)
    codigo_vence_en: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    # Ya enlazado: la huella de su llave. La llave en claro no se guarda.
    llave_huella: Mapped[str | None] = mapped_column(
        String(64), default=None, unique=True, index=True
    )
    enlazado_en: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    visto_en: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    quitado_en: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    @property
    def situacion(self) -> str:
        if self.quitado_en is not None:
            return "quitado"
        if self.llave_huella is not None:
            return "enlazado"
        if self.codigo_vence_en is not None and self.codigo_vence_en > ahora_peru_naive():
            return "esperando"
        return "vencido"

    def como_dict(self) -> dict:
        return {
            "id": self.id,
            "nombre": self.nombre,
            "situacion": self.situacion,
            "creado_en": self.creado_en.isoformat(),
            "enlazado_en": self.enlazado_en.isoformat() if self.enlazado_en else None,
            "visto_en": self.visto_en.isoformat() if self.visto_en else None,
        }


class EstadoDelLocal(Base):
    """Todo lo del salón de una sede, con su número de revisión."""

    __tablename__ = "estado_del_local"
    __table_args__ = (UniqueConstraint("negocio_id", "sede", name="uq_estado_del_local_sede"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    sede: Mapped[str] = mapped_column(String(60))
    rev: Mapped[int] = mapped_column(Integer, default=1)
    datos: Mapped[str] = mapped_column(Text)
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    actualizado_por: Mapped[int | None] = mapped_column(
        ForeignKey("equipos_del_local.id"), default=None
    )


class PresenciaEnElLocal(Base):
    """La última marca de vida de cada equipo en cada sede."""

    __tablename__ = "presencia_en_el_local"
    __table_args__ = (UniqueConstraint("equipo_id", "sede", name="uq_presencia_equipo_sede"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    equipo_id: Mapped[int] = mapped_column(ForeignKey("equipos_del_local.id"), index=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    sede: Mapped[str] = mapped_column(String(60))
    pantalla: Mapped[str] = mapped_column(String(20))
    ticketera: Mapped[bool] = mapped_column(Boolean, default=False)
    visto_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)


# --- enlazar ----------------------------------------------------------------


def _normalizar(codigo: str) -> str:
    return re.sub(r"[\s-]", "", codigo or "").upper()


def nuevo_codigo(sesion: Session, negocio: Negocio, nombre: str) -> tuple[EquipoDelLocal, str]:
    """Un equipo nuevo esperando que lo enlacen. El código sale UNA vez."""
    nombre = (nombre or "").strip()[:60] or "Equipo"
    crudo = "".join(secrets.choice(_ALFABETO) for _ in range(_LARGO_DEL_CODIGO))
    equipo = EquipoDelLocal(
        negocio_id=negocio.id,
        nombre=nombre,
        codigo_huella=huella(crudo),
        codigo_vence_en=ahora_peru_naive() + timedelta(minutes=MINUTOS_DEL_CODIGO),
    )
    sesion.add(equipo)
    sesion.commit()
    return equipo, f"{crudo[:4]}-{crudo[4:]}"


def enlazar(sesion: Session, codigo: str) -> tuple[EquipoDelLocal, str]:
    """Cambia un código vigente por la llave del equipo. Cada código sirve una vez."""
    limpio = _normalizar(codigo)
    if len(limpio) != _LARGO_DEL_CODIGO:
        raise ErrorDeSalon("El código tiene 8 letras y números, como ABCD-2345.")
    equipo = sesion.scalar(
        select(EquipoDelLocal).where(EquipoDelLocal.codigo_huella == huella(limpio))
    )
    ahora = ahora_peru_naive()
    if (
        equipo is None
        or equipo.quitado_en is not None
        or equipo.llave_huella is not None
        or equipo.codigo_vence_en is None
        or equipo.codigo_vence_en <= ahora
    ):
        raise ErrorDeSalon("Ese código no sirve: ya se usó, venció o no existe. Pide otro.")
    negocio = sesion.get(Negocio, equipo.negocio_id)
    if negocio is None or not negocio.activo:
        raise ErrorDeSalon("El negocio de ese código está desactivado.")

    llave = "salon_" + secrets.token_urlsafe(32)
    equipo.llave_huella = huella(llave)
    equipo.codigo_huella = None
    equipo.codigo_vence_en = None
    equipo.enlazado_en = ahora
    equipo.visto_en = ahora
    sesion.commit()
    return equipo, llave


def equipo_de_llave(sesion: Session, llave: str) -> EquipoDelLocal | None:
    """El equipo dueño de esa llave, si sigue enlazado y su negocio activo."""
    if not llave:
        return None
    equipo = sesion.scalar(
        select(EquipoDelLocal).where(EquipoDelLocal.llave_huella == huella(llave.strip()))
    )
    if equipo is None or equipo.quitado_en is not None:
        return None
    negocio = sesion.get(Negocio, equipo.negocio_id)
    if negocio is None or not negocio.activo:
        return None
    return equipo


def quitar(sesion: Session, equipo: EquipoDelLocal) -> None:
    """Le quita el permiso: su llave deja de servir y su código, si tenía, también."""
    equipo.quitado_en = ahora_peru_naive()
    equipo.llave_huella = None
    equipo.codigo_huella = None
    equipo.codigo_vence_en = None
    sesion.commit()


def equipos_de(sesion: Session, negocio: Negocio) -> list[EquipoDelLocal]:
    return list(
        sesion.scalars(
            select(EquipoDelLocal)
            .where(EquipoDelLocal.negocio_id == negocio.id)
            .order_by(EquipoDelLocal.creado_en.desc())
        )
    )


# --- el estado --------------------------------------------------------------


def _sede_valida(sede: str) -> str:
    if not SEDE.match(sede or ""):
        raise ErrorDeSalon("La sede se escribe con letras, números, punto, guion o guion bajo.")
    return sede


def _datos_en_texto(datos: object) -> str:
    if not isinstance(datos, dict):
        raise ErrorDeSalon("El estado del salón tiene que ser un objeto JSON.")
    texto = json.dumps(datos, ensure_ascii=False, separators=(",", ":"))
    if len(texto.encode("utf-8")) > MAXIMO_DATOS:
        raise ErrorDeSalon("El estado del salón pesa demasiado (más de 5 MB).")
    return texto


def _fila(sesion: Session, negocio_id: int, sede: str) -> EstadoDelLocal | None:
    return sesion.scalar(
        select(EstadoDelLocal).where(
            EstadoDelLocal.negocio_id == negocio_id, EstadoDelLocal.sede == sede
        )
    )


def revision(sesion: Session, equipo: EquipoDelLocal, sede: str) -> int | None:
    """Solo el número: es lo que el POS pregunta a cada rato."""
    return sesion.scalar(
        select(EstadoDelLocal.rev).where(
            EstadoDelLocal.negocio_id == equipo.negocio_id,
            EstadoDelLocal.sede == _sede_valida(sede),
        )
    )


def traer(sesion: Session, equipo: EquipoDelLocal, sede: str) -> dict | None:
    fila = _fila(sesion, equipo.negocio_id, _sede_valida(sede))
    if fila is None:
        return None
    return {"rev": fila.rev, "datos": json.loads(fila.datos)}


def crear(sesion: Session, equipo: EquipoDelLocal, sede: str, datos: object) -> int | None:
    """La primera vez de una sede. None si otro equipo la creó antes."""
    fila = EstadoDelLocal(
        negocio_id=equipo.negocio_id,
        sede=_sede_valida(sede),
        rev=1,
        datos=_datos_en_texto(datos),
        actualizado_por=equipo.id,
    )
    sesion.add(fila)
    try:
        sesion.commit()
    except IntegrityError:
        sesion.rollback()
        return None
    return 1


def guardar(
    sesion: Session, equipo: EquipoDelLocal, sede: str, datos: object, rev_base: int
) -> int | None:
    """Guarda solo si nadie escribió desde `rev_base`. None si hubo choque."""
    texto = _datos_en_texto(datos)
    resultado = sesion.execute(
        update(EstadoDelLocal)
        .where(
            EstadoDelLocal.negocio_id == equipo.negocio_id,
            EstadoDelLocal.sede == _sede_valida(sede),
            EstadoDelLocal.rev == rev_base,
        )
        .values(
            rev=EstadoDelLocal.rev + 1,
            datos=texto,
            actualizado_en=ahora_peru_naive(),
            actualizado_por=equipo.id,
        )
        .execution_options(synchronize_session=False)
    )
    sesion.commit()
    return rev_base + 1 if resultado.rowcount == 1 else None


# --- quién está conectado ---------------------------------------------------


def latir(
    sesion: Session, equipo: EquipoDelLocal, sede: str, pantalla: str, ticketera: bool
) -> None:
    if not PANTALLA.match(pantalla or ""):
        raise ErrorDeSalon("La pantalla se escribe en minúsculas, como mozo, cocina o caja.")
    sede = _sede_valida(sede)
    ahora = ahora_peru_naive()
    marca = sesion.scalar(
        select(PresenciaEnElLocal).where(
            PresenciaEnElLocal.equipo_id == equipo.id, PresenciaEnElLocal.sede == sede
        )
    )
    if marca is None:
        marca = PresenciaEnElLocal(equipo_id=equipo.id, negocio_id=equipo.negocio_id, sede=sede)
        sesion.add(marca)
    marca.pantalla = pantalla
    marca.ticketera = bool(ticketera)
    marca.visto_en = ahora
    equipo.visto_en = ahora
    sesion.commit()


def presentes(sesion: Session, equipo: EquipoDelLocal, sede: str) -> list[dict]:
    desde = ahora_peru_naive() - timedelta(hours=HORAS_DE_PRESENCIA)
    marcas = sesion.scalars(
        select(PresenciaEnElLocal)
        .join(EquipoDelLocal, EquipoDelLocal.id == PresenciaEnElLocal.equipo_id)
        .where(
            PresenciaEnElLocal.negocio_id == equipo.negocio_id,
            PresenciaEnElLocal.sede == _sede_valida(sede),
            PresenciaEnElLocal.visto_en >= desde,
            EquipoDelLocal.quitado_en.is_(None),
        )
    )
    return [
        {
            "pantalla": m.pantalla,
            "ticketera": m.ticketera,
            # Con milisegundos y no microsegundos: el Safari de un iPad no
            # sabe leer seis decimales y la presencia saldría como NaN.
            "visto": m.visto_en.isoformat(timespec="milliseconds") + ZONA_PERU,
        }
        for m in marcas
    ]


__all__ = [
    "MAXIMO_DATOS",
    "MINUTOS_DEL_CODIGO",
    "EquipoDelLocal",
    "ErrorDeSalon",
    "EstadoDelLocal",
    "PresenciaEnElLocal",
    "crear",
    "enlazar",
    "equipo_de_llave",
    "equipos_de",
    "guardar",
    "latir",
    "nuevo_codigo",
    "presentes",
    "quitar",
    "revision",
    "traer",
]
