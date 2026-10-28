"""Motor y sesión de base de datos.

SQLite en desarrollo, PostgreSQL cuando haya varios negocios emitiendo a la
vez. Los modelos evitan a propósito cualquier cosa exclusiva de SQLite para
que el cambio sea de cadena de conexión y nada más.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    """Raíz de los modelos ORM."""


def _crear_motor() -> Engine:
    url = settings.DATABASE_URL
    if url.startswith("sqlite"):
        archivo = url.split("///")[-1]
        if archivo and archivo != ":memory:":
            Path(archivo).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


motor = _crear_motor()
SesionLocal = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)


@event.listens_for(Engine, "connect")
def _configurar_sqlite(conexion, _registro) -> None:
    """Activa las garantías que SQLite deja apagadas por defecto.

    - `foreign_keys`: sin esto las claves foráneas son decorativas.
    - `journal_mode=WAL`: permite lecturas concurrentes con una escritura,
      que es justo el patrón de varias cajas emitiendo a la vez.
    """
    if conexion.__class__.__module__.startswith("sqlite3"):
        cursor = conexion.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def registrar_modelos() -> None:
    """Importa los modelos para que `Base.metadata` los conozca.

    Sin esto, `create_all` solo ve las tablas de los módulos que alguien
    haya importado por casualidad, y el esquema sale a medias.
    """
    from app.central import modelos as central_modelos  # noqa: F401
    from app.core import usuarios  # noqa: F401
    from app.negocios import (  # noqa: F401
        accesos,
        atencion,
        comprobantes,
        en_curso,
        identidad,
        modelos,
        padron,
        resumenes,
        salon,
        ticket,
    )
    from app.tributacion import ambiente, cambio  # noqa: F401


def crear_tablas(en: Engine | None = None) -> None:
    """Deja el esquema listo, sin migraciones.

    Hay dos caminos y la diferencia importa:

    - **Con migraciones** (`migraciones/versions/`): es el camino de verdad.
      Sabe crear, alterar, renombrar y rellenar, y deja constancia de en qué
      revisión está cada instalación. Es lo que se usa en cualquier base con
      datos de un cliente: `alembic upgrade head`.
    - **Sin ellas**: crea las tablas que falten y nada más. Sirve para las
      pruebas, que arrancan de cero en un archivo temporal, y para levantar
      algo rápido en desarrollo.

    Esta función hace lo segundo, y no más. Aplicar migraciones sola, en el
    arranque del servicio y sin que nadie mire, sobre datos tributarios de
    un tercero, es como se pierden datos: eso lo dispara una persona.

    Con un matiz que importa en la app de escritorio: `create_all` crea las
    tablas que falten, pero **nunca agrega una columna a una tabla que ya
    existe**. En un servidor eso lo arregla Alembic; en la máquina de un
    local, donde no hay nadie que corra migraciones, una base creada por una
    versión vieja se quedaría sin las columnas nuevas y todo reventaría con
    500. Por eso, después de crear, se reconcilian las columnas que falten.

    `en` es otra base que no es la del servicio: la restauración la usa para
    dejar una base restaurada igual que la dejaría el arranque.
    """
    registrar_modelos()
    Base.metadata.create_all(bind=en or motor)
    _agregar_columnas_que_falten(en or motor)


def _agregar_columnas_que_falten(motor: Engine) -> None:
    """Le agrega a cada tabla las columnas nuevas del modelo que no tenga.

    Es el punto ciego de `create_all`, y la causa de que una instalación
    vieja se rompa al actualizar el programa. Solo AGREGA -nunca borra ni
    cambia- así que no puede perder datos: una columna nueva nace en NULL, o
    con su valor por defecto si no admite NULL.

    No sustituye a Alembic para el servidor (renombrados, rellenos, cambios
    de tipo); resuelve el único caso que se da en un SQLite de escritorio:
    columnas que se sumaron entre una versión y la siguiente.
    """
    from sqlalchemy import inspect as inspeccionar
    from sqlalchemy import text

    inspector = inspeccionar(motor)
    with motor.begin() as conexion:
        for tabla in Base.metadata.sorted_tables:
            if not inspector.has_table(tabla.name):
                continue  # create_all ya la hizo entera
            existentes = {col["name"] for col in inspector.get_columns(tabla.name)}
            for columna in tabla.columns:
                if columna.name in existentes:
                    continue
                tipo = columna.type.compile(dialect=motor.dialect)
                ddl = f'ALTER TABLE "{tabla.name}" ADD COLUMN "{columna.name}" {tipo}'
                if not columna.nullable:
                    # SQLite exige un DEFAULT para agregar una columna NOT
                    # NULL a una tabla con filas. Se toma el del modelo.
                    ddl += f" NOT NULL DEFAULT {_literal_por_defecto(columna)}"
                conexion.execute(text(ddl))


def _literal_por_defecto(columna) -> str:
    """El valor por defecto de una columna, escrito para un ALTER de SQLite."""
    defecto = getattr(columna.default, "arg", None) if columna.default is not None else None
    if callable(defecto) or defecto is None:
        # Sin default explícito: lo neutro según el tipo.
        return (
            "''"
            if "CHAR" in str(columna.type).upper() or "TEXT" in str(columna.type).upper()
            else "0"
        )
    if isinstance(defecto, bool):
        return "1" if defecto else "0"
    if isinstance(defecto, (int, float)):
        return str(defecto)
    return "'" + str(defecto).replace("'", "''") + "'"


def obtener_sesion() -> Iterator[Session]:
    """Dependencia de FastAPI: una sesión por petición."""
    sesion = SesionLocal()
    try:
        yield sesion
    finally:
        sesion.close()


__all__ = [
    "Base",
    "SesionLocal",
    "crear_tablas",
    "motor",
    "obtener_sesion",
    "registrar_modelos",
]
