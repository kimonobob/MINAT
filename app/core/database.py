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


def crear_tablas() -> None:
    """Crea el esquema si no existe.

    Alcanza mientras el esquema solo crece. Cuando haya negocios en
    producción hará falta una herramienta de migraciones.
    """
    from app.negocios import comprobantes, modelos  # noqa: F401  (registra los modelos)

    Base.metadata.create_all(bind=motor)


def obtener_sesion() -> Iterator[Session]:
    """Dependencia de FastAPI: una sesión por petición."""
    sesion = SesionLocal()
    try:
        yield sesion
    finally:
        sesion.close()


__all__ = ["Base", "SesionLocal", "crear_tablas", "motor", "obtener_sesion"]
