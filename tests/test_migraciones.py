"""Las migraciones dejan la misma base que describen los modelos.

Existe porque la auditoría de MINAT 1.0 encontró una tabla de los modelos
(`ruc_consultados`) que ninguna migración creaba. En las PC de los locales
no se notaba -ahí `crear_tablas` crea lo que falta-, pero un servidor
manejado con Alembic se habría quedado sin ella. Esta prueba lo hubiera
visto el día que se agregó el modelo.
"""

import pytest
from sqlalchemy import create_engine, inspect


@pytest.fixture
def base_migrada(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    from app.core.config import settings

    url = f"sqlite:///{tmp_path / 'migrada.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    motor = create_engine(url)
    try:
        yield motor
    finally:
        motor.dispose()


@pytest.fixture
def base_de_modelos(tmp_path):
    from app.core.database import Base, registrar_modelos

    registrar_modelos()
    motor = create_engine(f"sqlite:///{tmp_path / 'modelos.db'}")
    Base.metadata.create_all(motor)
    try:
        yield motor
    finally:
        motor.dispose()


def _esquema(motor) -> dict[str, set[str]]:
    lector = inspect(motor)
    return {
        tabla: {columna["name"] for columna in lector.get_columns(tabla)}
        for tabla in lector.get_table_names()
        if tabla != "alembic_version"
    }


def test_las_migraciones_crean_todas_las_tablas_y_columnas(base_migrada, base_de_modelos):
    migrada, modelos = _esquema(base_migrada), _esquema(base_de_modelos)

    assert set(modelos) - set(migrada) == set(), "tablas del modelo sin migración"
    for tabla, columnas in modelos.items():
        assert columnas - migrada[tabla] == set(), f"{tabla}: columnas sin migración"


def test_la_migracion_del_historial_no_revienta_si_la_tabla_ya_existe(tmp_path, monkeypatch):
    """En una PC de local, crear_tablas pudo crearla antes que Alembic."""
    from alembic import command
    from alembic.config import Config

    from app.core.config import settings
    from app.core.database import Base, registrar_modelos

    url = f"sqlite:///{tmp_path / 'escritorio.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    configuracion = Config("alembic.ini")
    command.upgrade(configuracion, "9b4f1e2c7a05")  # la revisión anterior

    registrar_modelos()
    motor = create_engine(url)
    Base.metadata.create_all(motor)  # lo que hace crear_tablas al arrancar
    motor.dispose()

    command.upgrade(configuracion, "head")
