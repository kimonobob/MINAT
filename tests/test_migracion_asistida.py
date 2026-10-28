"""La base se pone al día sola al arrancar, y si algo falla queda como estaba.

El caso que lo motivó es el de la PC del desarrollo: la base anotada en la
migración 0008 y el código en la 0011. `crear_tablas` ya había agregado las
columnas al arrancar, así que `alembic upgrade head` reventaba con
"columna duplicada" (0009 y 0010 no miraban antes de agregar), y
`revisar_produccion` la marcaba GRAVE para siempre.
"""

import sqlite3

import pytest
from sqlalchemy import create_engine, text

from app.core import migracion
from app.core.database import crear_tablas


@pytest.fixture
def motor(tmp_path):
    motor = create_engine(f"sqlite:///{(tmp_path / 'data' / 'minat.db').as_posix()}")
    (tmp_path / "data").mkdir()
    try:
        yield motor
    finally:
        motor.dispose()


def _alembic_hasta(motor, revision: str) -> None:
    from alembic import command
    from alembic.config import Config

    configuracion = Config("alembic.ini")
    configuracion.attributes["url"] = motor.url.render_as_string(hide_password=False)
    command.upgrade(configuracion, revision)


def _un_negocio(motor) -> None:
    with motor.begin() as conexion:
        conexion.execute(
            text(
                "INSERT INTO negocios (ruc, razon_social, segmento, direccion, ubigeo, "
                "departamento, provincia, distrito, codigo_establecimiento, llave_huella, "
                "activo, creado_en, tasa_igv) VALUES ('20123456786', 'CHIFA DE PRUEBA SAC', "
                "'restaurante', 'Jr. Lima 1', '210101', 'PUNO', 'PUNO', 'PUNO', '0000', 'x', "
                "1, '2026-10-28 00:00:00', 10.5)"
            )
        )


def _negocios(motor) -> list:
    with motor.connect() as conexion:
        return conexion.execute(text("SELECT ruc FROM negocios")).scalars().all()


def test_la_historia_del_codigo_es_la_de_alembic():
    """Una migración nueva que no se anote en HISTORIA rompe esta prueba.

    Y al anotarla hay que decidir si es solo de esquema (SOLO_ESQUEMA) o si
    mueve datos (MUEVEN_DATOS): de eso depende si una base sin revisión se
    puede completar con crear_tablas o hay que migrarla a mano.
    """
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    guion = ScriptDirectory.from_config(Config("alembic.ini"))
    en_orden = tuple(r.revision for r in reversed(list(guion.walk_revisions())))
    assert en_orden == migracion.HISTORIA
    assert guion.get_current_head() == migracion.REVISION_DEL_ESQUEMA

    sin_clasificar = set(migracion.HISTORIA) - migracion.SOLO_ESQUEMA - migracion.MUEVEN_DATOS
    assert not sin_clasificar, f"clasificar en SOLO_ESQUEMA o MUEVEN_DATOS: {sin_clasificar}"
    assert not migracion.SOLO_ESQUEMA & migracion.MUEVEN_DATOS, "una sola clase cada una"
    assert set(migracion.HISTORIA) >= migracion.SOLO_ESQUEMA | migracion.MUEVEN_DATOS


def test_una_migracion_sin_clasificar_cuenta_como_de_datos(motor, monkeypatch):
    """Si alguien la anota en HISTORIA y se olvida de clasificarla, se falla cerrado."""
    crear_tablas(motor)
    monkeypatch.setattr(migracion, "HISTORIA", (*migracion.HISTORIA, "0c0c0c0c0c0c"))

    with pytest.raises(migracion.ErrorDeMigracion, match="0c0c0c0c0c0c"):
        migracion.preparar_base(motor)
    assert migracion.revision_de(motor) is None, "no se anotó nada"


@pytest.mark.parametrize("revision", migracion.HISTORIA[:-1])
def test_desde_cada_revision_publicada_se_llega_a_la_ultima(tmp_path, revision):
    """Cada versión que se instaló alguna vez tiene su revisión; todas suben."""
    (tmp_path / "data").mkdir()
    motor = create_engine(f"sqlite:///{(tmp_path / 'data' / 'minat.db').as_posix()}")
    try:
        _alembic_hasta(motor, revision)

        resultado = migracion.preparar_base(motor)

        assert (resultado.como, resultado.antes) == ("alembic", revision)
        assert migracion.revision_de(motor) == migracion.REVISION_DEL_ESQUEMA
        assert migracion.faltantes(motor) == []
        assert resultado.copia.is_file()
    finally:
        motor.dispose()


@pytest.mark.parametrize("revision", migracion.HISTORIA[:-1])
def test_una_base_sin_anotar_de_cada_revision_se_completa(tmp_path, revision):
    """Las del .exe viejo: el esquema de una versión, sin alembic_version."""
    (tmp_path / "data").mkdir()
    motor = create_engine(f"sqlite:///{(tmp_path / 'data' / 'minat.db').as_posix()}")
    try:
        _alembic_hasta(motor, revision)
        with motor.begin() as conexion:
            conexion.execute(text("DROP TABLE alembic_version"))

        resultado = migracion.preparar_base(motor)

        assert (resultado.como, resultado.antes) == ("reconciliada", None)
        assert migracion.revision_de(motor) == migracion.REVISION_DEL_ESQUEMA
        assert migracion.faltantes(motor) == []
    finally:
        motor.dispose()


def test_sin_alembic_una_base_atrasada_no_se_toca(motor, monkeypatch):
    """Antes se reconciliaba a mano y se anotaba la última: ahora no se adivina."""
    _alembic_hasta(motor, "5e3a1c8f2b64")
    monkeypatch.setattr(migracion, "carpeta_de_migraciones", lambda: None)

    with pytest.raises(migracion.ErrorDeMigracion, match="no trae las migraciones"):
        migracion.preparar_base(motor)
    assert migracion.revision_de(motor) == "5e3a1c8f2b64"


def test_una_base_sin_revision_no_se_salta_una_migracion_de_datos(motor, monkeypatch):
    crear_tablas(motor)
    monkeypatch.setattr(migracion, "SOLO_ESQUEMA", frozenset(migracion.HISTORIA[:-1]))

    with pytest.raises(migracion.ErrorDeMigracion, match="mueven datos"):
        migracion.preparar_base(motor)
    assert migracion.revision_de(motor) is None, "no se anotó nada"


def test_una_revision_desconocida_no_se_toca(motor):
    """Una base de una versión más nueva, o de otra rama: bajarla rompería todo."""
    crear_tablas(motor)
    with motor.begin() as conexion:
        conexion.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
        conexion.execute(text("INSERT INTO alembic_version VALUES ('ffffffffffff')"))

    with pytest.raises(migracion.ErrorDeMigracion, match="no conoce"):
        migracion.preparar_base(motor)
    assert migracion.revision_de(motor) == "ffffffffffff"


def test_una_base_nueva_queda_completa_y_anotada(motor):
    resultado = migracion.preparar_base(motor)

    assert resultado.como == "nueva"
    assert migracion.revision_de(motor) == migracion.REVISION_DEL_ESQUEMA
    assert migracion.faltantes(motor) == []


def test_una_base_al_dia_no_se_toca(motor):
    migracion.preparar_base(motor)
    resultado = migracion.preparar_base(motor)
    assert (resultado.como, resultado.copia) == ("nada", None)


def test_una_base_de_escritorio_que_nunca_se_anoto(motor):
    """Creada por crear_tablas, como en toda PC de local hasta ahora."""
    crear_tablas(motor)
    _un_negocio(motor)

    resultado = migracion.preparar_base(motor)

    assert resultado.como == "reconciliada"
    assert migracion.revision_de(motor) == migracion.REVISION_DEL_ESQUEMA
    assert resultado.copia.is_file()
    assert _negocios(motor) == ["20123456786"]


def test_la_base_atrasada_con_las_columnas_ya_agregadas(motor):
    """La PC del desarrollo: anotada en 0008, con lo de 0009 y 0010 ya puesto."""
    _alembic_hasta(motor, "5e3a1c8f2b64")
    crear_tablas(motor)  # lo que hizo el arranque, versión tras versión
    _un_negocio(motor)

    resultado = migracion.preparar_base(motor)

    assert resultado.como == "alembic"
    assert resultado.antes == "5e3a1c8f2b64"
    assert migracion.revision_de(motor) == migracion.REVISION_DEL_ESQUEMA
    assert migracion.faltantes(motor) == []
    assert _negocios(motor) == ["20123456786"]


def test_si_algo_falla_la_base_queda_como_estaba(motor, monkeypatch):
    crear_tablas(motor)
    _un_negocio(motor)

    def revienta(_motor):
        raise RuntimeError("se cortó la luz")

    monkeypatch.setattr(migracion, "_verificar", revienta)

    with pytest.raises(migracion.ErrorDeMigracion, match="Quedó como estaba"):
        migracion.preparar_base(motor)

    assert migracion.revision_de(motor) is None, "volvió la copia, sin anotar"
    assert _negocios(motor) == ["20123456786"]
    archivo = motor.url.database
    assert sqlite3.connect(archivo).execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_postgres_atrasado_no_se_migra_solo(monkeypatch):
    class Dialecto:
        name = "postgresql"

    class MotorFalso:
        dialect = Dialecto()

    monkeypatch.setattr(migracion, "revision_de", lambda motor: "5e3a1c8f2b64")

    class Lector:
        def get_table_names(self):
            return ["negocios"]

    monkeypatch.setattr(migracion, "inspect", lambda motor: Lector())
    with pytest.raises(migracion.ErrorDeMigracion, match=r"scripts\.actualizar"):
        migracion.preparar_base(MotorFalso())
