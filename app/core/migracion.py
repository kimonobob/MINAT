"""Llevar la base al esquema del código al arrancar, con red debajo.

Antes, en la PC de un local nadie corría `alembic upgrade head`: la app
creaba lo que faltaba (`crear_tablas`) y la base se quedaba anotada en una
revisión vieja para siempre. `revisar_produccion` la marcaba GRAVE y el
instalador se negaba; y una migración que no fuera "agregar una columna"
no habría tenido quién la aplicara.

Ahora el arranque (la app de escritorio y `run.py`) llama a
`preparar_base`, que:

1. si la base ya está al día, no toca nada;
2. si no, saca primero una copia (`data/archivo/antes-de-actualizar-*.db`);
3. si la base está anotada en una revisión vieja, aplica las migraciones con
   Alembic, que viaja también dentro del .exe. Sin Alembic no se adivina:
   se niega a arrancar;
4. si la base nunca se anotó (la creó `crear_tablas` en una versión vieja
   del .exe), la completa con `crear_tablas` y la anota, pero SOLO si todas
   las migraciones del medio son de esquema (ver `SOLO_ESQUEMA`). Una que
   mueve datos no se puede saltar: ahí también se niega;
5. comprueba que el esquema quedó completo y la base íntegra;
6. si algo falla, vuelve a poner la copia y no arranca.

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

# Las migraciones, de la primera a la última. tests/test_migracion_asistida.py
# comprueba que sea exactamente la historia de Alembic: una migración nueva
# que no se anote acá rompe esa prueba.
HISTORIA = (
    "ad1e7dc17e61",  # 0001 esquema inicial
    "52a51f284993",  # 0002 anchos del migrador casero
    "7f2b0c5ae441",  # 0003 tipo de cambio y atención
    "9c4d1e8b7a02",  # 0004 plantilla del ticket
    "4b8e2f6c91d7",  # 0005 DNI consultados
    "2d7a9c04e5b1",  # 0006 usuarios y sesiones
    "8f1c3b6d2a90",  # 0007 segundo factor
    "5e3a1c8f2b64",  # 0008 cuenta de negocio
    "7c2d9a4e1f38",  # 0009 interfaz del negocio
    "9b4f1e2c7a05",  # 0010 licencia del negocio
    "3e7a5c1d9b20",  # 0011 historial y RUC consultados
    "6d2f8b1a4c37",  # 0012 salón del local
    "8a3e6f0c2d91",  # 0013 ambiente de emisión
    "c4e9b2d7f610",  # 0014 tasa de IGV programada
)

# La revisión que describe el esquema de ESTE código: la última.
REVISION_DEL_ESQUEMA = HISTORIA[-1]

# Cada migración se clasifica a mano en uno de estos dos grupos, y la prueba
# de HISTORIA no deja pasar una sin clasificar. No se deducen de HISTORIA a
# propósito: así una migración nueva nunca queda como "solo de esquema" sin
# que alguien lo haya decidido.
#
# Las que solo crean tablas, columnas o índices. Una base que crear_tablas
# completó queda igual que si las hubiera corrido, así que se pueden anotar
# sin correrlas. Las catorce de MINAT 1.0 son así: ninguna inserta, actualiza
# ni borra filas (revisadas una por una el 28/10/2026).
SOLO_ESQUEMA = frozenset(
    {
        "ad1e7dc17e61",
        "52a51f284993",
        "7f2b0c5ae441",
        "9c4d1e8b7a02",
        "4b8e2f6c91d7",
        "2d7a9c04e5b1",
        "8f1c3b6d2a90",
        "5e3a1c8f2b64",
        "7c2d9a4e1f38",
        "9b4f1e2c7a05",
        "3e7a5c1d9b20",
        "6d2f8b1a4c37",  # 0012: tres tablas nuevas, sin datos
        "8a3e6f0c2d91",  # 0013: una tabla nueva; su fila la pone el arranque
        "c4e9b2d7f610",  # 0014: dos columnas vacías
    }
)

# Las que mueven o rellenan datos. Una base sin revisión que necesite alguna
# no se completa con crear_tablas: no se toca y MINAT no arranca. Lo mismo
# pasa con una que no esté en SOLO_ESQUEMA, aunque falte anotarla acá.
MUEVEN_DATOS: frozenset[str] = frozenset()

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

    # Lo que no se puede hacer bien, no se intenta: antes de tocar nada.
    migraciones = carpeta_de_migraciones()
    atrasada = antes is not None and antes != REVISION_DEL_ESQUEMA
    if atrasada and antes not in HISTORIA:
        raise ErrorDeMigracion(
            f"La base está en {antes}, una revisión que este MINAT no conoce: "
            "es de una versión más nueva o de otra rama. No se toca."
        )
    if atrasada and migraciones is None:
        raise ErrorDeMigracion(
            f"La base está en {antes} y el código en {REVISION_DEL_ESQUEMA}, y este "
            "MINAT no trae las migraciones para ponerla al día. No se toca."
        )
    if antes is None:
        con_datos = [r for r in HISTORIA if r not in SOLO_ESQUEMA]
        if con_datos:
            raise ErrorDeMigracion(
                "La base no dice en qué revisión está, y entre medio hay migraciones "
                f"que mueven datos ({', '.join(con_datos)}): no se pueden saltar. "
                "Hay que migrarla a mano, después de un respaldo."
            )

    copia = _copiar(motor, antes)
    try:
        if atrasada:
            _alembic(motor, migraciones)
            como = "alembic"
        else:
            como = "reconciliada"
        # Lo que falte después (una base que nunca se anotó, o columnas del
        # modelo sin migración) lo completa crear_tablas: crea lo que falta y
        # agrega columnas, nunca borra.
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
    "HISTORIA",
    "MUEVEN_DATOS",
    "REVISION_DEL_ESQUEMA",
    "SOLO_ESQUEMA",
    "ErrorDeMigracion",
    "Resultado",
    "carpeta_de_migraciones",
    "faltantes",
    "preparar_base",
    "revision_de",
]
