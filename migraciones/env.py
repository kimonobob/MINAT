"""Cómo Alembic encuentra el esquema y la base de MINAT.

Dos cosas que este archivo resuelve y conviene no tocar sin entenderlas:

1. **La dirección de la base sale de la configuración, no de alembic.ini.**
   Cada instalación tiene la suya —SQLite en la PC de un local, PostgreSQL
   en un servidor— y tener la cadena de conexión escrita en dos sitios es la
   forma clásica de migrar la base equivocada.

2. **En SQLite se usa `render_as_batch`.** SQLite no sabe alterar ni borrar
   columnas: hay que crear la tabla nueva, copiar y renombrar. Alembic lo
   hace solo con eso encendido. Sin esto, la primera migración que cambie un
   tipo falla en la máquina de un cliente, que es el peor sitio para
   descubrirlo.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.core.config import settings
from app.core.database import Base, registrar_modelos

config = context.config

if config.config_file_name is not None:
    # Sin `disable_existing_loggers=False`, correr una migración desde el
    # mismo proceso (las pruebas, un script) apaga los registros de MINAT
    # que ya estaban configurados, y lo que falle después pasa en silencio.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# Sin esto, `Base.metadata` está a medias y el autogenerado propondría
# borrar las tablas que no vio.
registrar_modelos()
target_metadata = Base.metadata

# Quien migra desde código (app/core/migracion.py) dice QUÉ base, y se usa
# esa. Así no hay forma de que una migración llamada para una base termine
# corriendo sobre la de la configuración.
_URL = config.attributes.get("url") or settings.DATABASE_URL
config.set_main_option("sqlalchemy.url", _URL.replace("%", "%%"))


def _es_sqlite() -> bool:
    return _URL.startswith("sqlite")


def _apagar_claves_foraneas(motor) -> None:
    """Apaga las claves foráneas mientras dura la migración, en SQLite.

    Hace falta porque SQLite no sabe alterar una columna: recrea la tabla
    entera y no puede borrar la vieja mientras otras la referencien.

    Y hay que hacerlo **al conectar**, no después, por dos razones que
    cuestan una tarde descubrir:

    1. `PRAGMA foreign_keys` se ignora en silencio dentro de una
       transacción. Ejecutarlo sobre una conexión ya abierta no hace nada
       y no avisa.
    2. MINAT registra un listener global que las enciende en cada conexión
       nueva (`core/database.py`), así que cualquier motor creado después
       de importar la aplicación las trae puestas.

    Este listener corre después del de la aplicación y sobre este motor
    solamente. Es seguro porque las migraciones se aplican con el servicio
    detenido; dejarlas apagadas en marcha no lo sería.
    """
    from sqlalchemy import event

    @event.listens_for(motor, "connect")
    def _sin_foraneas(conexion, _registro):  # pragma: no cover - depende del driver
        cursor = conexion.cursor()
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.close()


def run_migrations_offline() -> None:
    """Genera el SQL sin conectarse, para revisarlo antes de aplicarlo."""
    context.configure(
        url=_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=_es_sqlite(),
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    conexion_config = config.get_section(config.config_ini_section, {})
    motor = engine_from_config(conexion_config, prefix="sqlalchemy.", poolclass=pool.NullPool)

    if _es_sqlite():
        _apagar_claves_foraneas(motor)

    with motor.connect() as conexion:
        context.configure(
            connection=conexion,
            target_metadata=target_metadata,
            # SQLite no altera columnas; Alembic las recrea si se le pide.
            render_as_batch=_es_sqlite(),
            # Que note también los cambios de tipo, no solo de columnas.
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
