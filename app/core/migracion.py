"""Llevar la base al esquema del código al arrancar, con red debajo.

Antes, en la PC de un local nadie corría `alembic upgrade head`: la app
creaba lo que faltaba (`crear_tablas`) y la base se quedaba anotada en una
revisión vieja para siempre. `revisar_produccion` la marcaba GRAVE y el
instalador se negaba; y una migración que no fuera "agregar una columna"
no habría tenido quién la aplicara.

Ahora el arranque (la app de escritorio y `run.py` fuera de desarrollo)
llama a `preparar_base`, que:

1. si la base ya está al día, no toca nada;
2. si no, saca primero una copia (`data/archivo/antes-de-actualizar-*.db`);
3. aplica las migraciones con Alembic cuando están (servidor, desarrollo),
   y si no están (el .exe no las lleva) reconcilia con `crear_tablas`;
4. comprueba que el esquema quedó completo y la base íntegra;
5. si algo falla, vuelve a poner la copia y no arranca.

Solo SQLite se migra solo. En PostgreSQL hay un operador y un `pg_dump`
que esta función no puede sacar: si la base está atrasada, se niega a
arrancar y dice qué correr.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from app.core.registro import obtener

registro = obtener("migracion")

# La revisión de Alembic que describe el esquema de ESTE código. La app de
# escritorio no lleva las migraciones y la necesita para anotar la base;
# tests/test_migracion_asistida.py comprueba que sea la última de verdad.
REVISION_DEL_ESQUEMA = "3e7a5c1d9b20"

RAIZ = Path(__file__).resolve().parents[2]


class ErrorDeMigracion(Exception):
    """La base no se pudo llevar al esquema del código. Se dejó como estaba."""


@dataclass(frozen=True)
class Resultado:
    como: str  # "nada", "nueva", "alembic" o "reconciliada"
    antes: str | None
    despues: str
    copia: Path | None = None


def revision_de(motor: Engine) -> str | None:
    """En qué revisión está anotada la base; None si nunca se anotó."""
    if "alembic_version" not in inspect(motor).get_table_names():
        return None
    with motor.connect() as conexion:
        return conexion.execute(text("SELECT version_num FROM alembic_version")).scalar()


def faltantes(motor: Engine) -> list[str]:
    """Tablas y columnas del modelo que la base no tiene."""
    from app.core.database import Base, registrar_modelos

    registrar_modelos()
    lector = inspect(motor)
    tablas = set(lector.get_table_names())
    faltan = []
    for tabla in Base.metadata.sorted_tables:
        if tabla.name not in tablas:
            faltan.append(tabla.name)
            continue
        columnas = {c["name"] for c in lector.get_columns(tabla.name)}
        faltan += [f"{tabla.name}.{c.name}" for c in tabla.columns if c.name not in columnas]
    return faltan


def carpeta_de_migraciones() -> Path | None:
    """Las migraciones de Alembic, si viajan con este código y Alembic también."""
    try:
        import alembic  # noqa: F401
    except ImportError:
        return None
    candidatas = [RAIZ]
    empaquetado = getattr(sys, "_MEIPASS", None)
    if empaquetado:
        candidatas.insert(0, Path(empaquetado))
    for base in candidatas:
        if (base / "alembic.ini").is_file() and (base / "migraciones" / "env.py").is_file():
            return base
    return None


def preparar_base(motor: Engine | None = None) -> Resultado:
    """Deja la base en el esquema del código, o la deja como estaba y avisa."""
    from app.core import database

    motor = motor or database.motor
    antes = revision_de(motor)
    tablas = inspect(motor).get_table_names()

    if not tablas:
        # Instalación nueva: no hay nada que copiar ni que perder.
        database.crear_tablas(motor)
        _anotar(motor, REVISION_DEL_ESQUEMA)
        return Resultado("nueva", None, REVISION_DEL_ESQUEMA)

    if antes == REVISION_DEL_ESQUEMA and not faltantes(motor):
        return Resultado("nada", antes, antes)

    if motor.dialect.name != "sqlite":
        raise ErrorDeMigracion(
            f"La base está en {antes or 'ninguna revisión'} y el código en "
            f"{REVISION_DEL_ESQUEMA}. En {motor.dialect.name} se migra a mano, después de "
            "un respaldo: python -m scripts.actualizar --aplicar"
        )

    copia = _copiar(motor, antes)
    try:
        como = "reconciliada"
        migraciones = carpeta_de_migraciones()
        if migraciones is not None and antes is not None:
            _alembic(motor, migraciones)
            como = "alembic"
        # Lo que Alembic no sabe (una base que nunca se anotó) o no tiene
        # (el .exe no lleva las migraciones) lo completa crear_tablas: crea
        # lo que falta y agrega columnas, nunca borra.
        database.crear_tablas(motor)
        _anotar(motor, REVISION_DEL_ESQUEMA)
        _verificar(motor)
    except Exception as error:
        _volver_a(copia, motor)
        registro.error("La actualización de la base falló; se dejó como estaba: %s", error)
        raise ErrorDeMigracion(
            f"No se pudo actualizar la base ({error}). Quedó como estaba; "
            f"la copia previa está en {copia}."
        ) from error

    registro.info(
        "Base actualizada de %s a %s (%s). Copia previa: %s",
        antes or "sin revisión",
        REVISION_DEL_ESQUEMA,
        como,
        copia,
    )
    return Resultado(como, antes, REVISION_DEL_ESQUEMA, copia)


# --- piezas ----------------------------------------------------------------


def _archivo(motor: Engine) -> Path:
    return Path(motor.url.database).resolve()


def _copiar(motor: Engine, revision: str | None) -> Path:
    """Una copia consistente antes de tocar nada (incluye lo que esté en el WAL)."""
    from app.core import respaldo
    from app.tributacion.domain.tiempo import ahora_peru_naive

    destino = (
        _archivo(motor).parent
        / "archivo"
        / f"antes-de-actualizar-{revision or 'sin-revision'}-{ahora_peru_naive():%Y%m%d-%H%M%S}.db"
    )
    destino.parent.mkdir(parents=True, exist_ok=True)
    respaldo.copiar_base(_archivo(motor), destino)
    return destino


def _alembic(motor: Engine, base: Path) -> None:
    from alembic import command
    from alembic.config import Config

    configuracion = Config(str(base / "alembic.ini"))
    configuracion.set_main_option("script_location", str(base / "migraciones"))
    configuracion.attributes["url"] = motor.url.render_as_string(hide_password=False)
    motor.dispose()
    command.upgrade(configuracion, "head")


def _volver_a(copia: Path, motor: Engine) -> None:
    """Pone la copia previa en su lugar. Sin el WAL viejo: es de la base rota."""
    motor.dispose()
    archivo = _archivo(motor)
    for sobrante in (Path(f"{archivo}-wal"), Path(f"{archivo}-shm")):
        sobrante.unlink(missing_ok=True)
    shutil.copy2(copia, archivo)


def _anotar(motor: Engine, revision: str) -> None:
    with motor.begin() as conexion:
        conexion.execute(
            text(
                "CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL, "
                "CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num))"
            )
        )
        conexion.execute(text("DELETE FROM alembic_version"))
        conexion.execute(
            text("INSERT INTO alembic_version (version_num) VALUES (:r)"), {"r": revision}
        )


def _verificar(motor: Engine) -> None:
    faltan = faltantes(motor)
    if faltan:
        raise ErrorDeMigracion(f"quedaron sin crear: {', '.join(faltan[:5])}")
    with motor.connect() as conexion:
        estado = conexion.execute(text("PRAGMA integrity_check")).scalar()
    if estado != "ok":
        raise ErrorDeMigracion(f"integrity_check: {estado}")


__all__ = [
    "REVISION_DEL_ESQUEMA",
    "ErrorDeMigracion",
    "Resultado",
    "carpeta_de_migraciones",
    "faltantes",
    "preparar_base",
    "revision_de",
]
