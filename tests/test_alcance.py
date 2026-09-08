"""Cada cuenta ve lo suyo: MINAT ve todo, el negocio solo el suyo.

Es el modelo que pidio el dueno: el crea negocios y ve la cartera entera;
cada dueno de chifa entra unicamente a lo suyo, configura su certificado y
su ticket, pero no crea negocios ni se entera de que existen los demas.

Lo que se prueba aca no es que "funcione" -eso es lo facil- sino los limites
que sostienen el modelo el dia que una cuenta de negocio intente mirar de
mas: que no vea, que no toque, y que ni siquiera pueda confirmar que otro
negocio existe.
"""

import pytest

from app.core import usuarios
from app.core.usuarios import Rol, crear_usuario
from tests.test_maestro import LLAVE_ADMIN, admin, otro_negocio  # noqa: F401  (fixtures)

BASE = "/api/v1/maestro"
SES = "/api/v1/sesion"
CLAVE = "cuatro dragones puno"


@pytest.fixture
def dueno_minat(sesion):
    return crear_usuario(
        sesion, correo="eddy@minat.pe", nombre="Eddy", contrasena=CLAVE, rol=Rol.DUENO
    )


# El secreto TOTP de la cuenta de negocio de prueba, para poder entrar: los
# negocios están obligados a usar segundo factor.
_SECRETO_NEGOCIO = {}


@pytest.fixture
def cuenta_del_negocio(sesion, negocio):
    """Una cuenta atada al negocio, con su segundo factor ya activo.

    El 2FA es obligatorio para los negocios, así que una cuenta sin él no
    operaría; la fixture lo deja listo para que las pruebas midan el
    ALCANCE, no el enrolamiento (eso se prueba aparte).
    """
    from app.core import dos_pasos, usuarios

    u = crear_usuario(
        sesion,
        correo="chifa@correo.pe",
        nombre="Dueño del chifa",
        contrasena=CLAVE,
        rol=Rol.NEGOCIO,
        negocio_id=negocio.id,
    )
    alta = usuarios.iniciar_dos_pasos(sesion, u)
    usuarios.confirmar_dos_pasos(
        sesion, u, dos_pasos.codigo_de(alta.secreto, dos_pasos.paso_actual())
    )
    _SECRETO_NEGOCIO["chifa@correo.pe"] = alta.secreto
    return u


def entrar(cliente, correo, contrasena=CLAVE):
    """Entra. Si la cuenta tiene 2FA de prueba, manda el código."""
    from app.core import dos_pasos

    cuerpo = {"correo": correo, "contrasena": contrasena}
    secreto = _SECRETO_NEGOCIO.get(correo)
    if secreto:
        cuerpo["codigo"] = dos_pasos.codigo_de(secreto, dos_pasos.paso_actual() + 1)
    return cliente.post(SES, json=cuerpo)


# --- el modelo de roles ----------------------------------------------------


def test_una_cuenta_de_negocio_puede_nacer_sin_negocio(sesion):
    """Se crea y se regulariza después: negocio opcional al alta."""
    u = crear_usuario(sesion, correo="x@y.pe", nombre="X", contrasena=CLAVE, rol=Rol.NEGOCIO)
    assert u.por_regularizar is True


def test_una_cuenta_de_minat_no_se_ata_a_un_negocio(sesion, negocio):
    with pytest.raises(usuarios.ErrorDeUsuario, match="toda la cartera"):
        crear_usuario(
            sesion,
            correo="x@y.pe",
            nombre="X",
            contrasena=CLAVE,
            rol=Rol.OPERADOR,
            negocio_id=negocio.id,
        )


def test_el_negocio_administra_pero_no_crea_negocios():
    from app.core.usuarios import PERMISOS, Permiso

    puede = PERMISOS[Rol.NEGOCIO]
    assert Permiso.ADMINISTRAR in puede
    assert Permiso.CARTERA not in puede
    assert Permiso.USUARIOS not in puede


# --- lo que ve cada cuenta -------------------------------------------------


def test_minat_ve_toda_la_cartera(cliente_sin_llave, sesion, dueno_minat, negocio, otro_negocio):  # noqa: F811
    entrar(cliente_sin_llave, "eddy@minat.pe")

    datos = cliente_sin_llave.get(f"{BASE}/negocios").json()

    assert datos["cantidad"] == 2


def test_el_negocio_ve_solo_el_suyo(
    cliente_sin_llave,
    sesion,
    cuenta_del_negocio,
    negocio,
    otro_negocio,  # noqa: F811
):
    entrar(cliente_sin_llave, "chifa@correo.pe")

    datos = cliente_sin_llave.get(f"{BASE}/negocios").json()

    assert datos["cantidad"] == 1
    assert datos["negocios"][0]["ruc"] == negocio.ruc


def test_el_negocio_no_abre_la_ficha_de_otro(
    cliente_sin_llave,
    sesion,
    cuenta_del_negocio,
    otro_negocio,  # noqa: F811
):
    """Y da 404, no 403: un 403 confirmaría que ese negocio existe."""
    entrar(cliente_sin_llave, "chifa@correo.pe")

    respuesta = cliente_sin_llave.get(f"{BASE}/negocios/{otro_negocio.ruc}")

    assert respuesta.status_code == 404


def test_el_negocio_solo_ve_sus_comprobantes(
    cliente_sin_llave,
    sesion,
    cuenta_del_negocio,
    negocio,
    otro_negocio,  # noqa: F811
):
    from tests.test_panel import guardar

    guardar(sesion, negocio, 1)
    guardar(sesion, otro_negocio, 1)
    entrar(cliente_sin_llave, "chifa@correo.pe")

    datos = cliente_sin_llave.get(f"{BASE}/comprobantes").json()

    rucs = {c["negocio"]["ruc"] for c in datos["comprobantes"]}
    assert rucs == {negocio.ruc}


# --- lo que no puede hacer -------------------------------------------------


def test_el_negocio_no_da_de_alta_negocios(cliente_sin_llave, sesion, cuenta_del_negocio):
    """Crear negocios es de MINAT. Una cuenta de negocio no tiene CARTERA."""
    entrar(cliente_sin_llave, "chifa@correo.pe")

    from tests.test_alta_negocio import cuerpo

    respuesta = cliente_sin_llave.post(f"{BASE}/negocios", json=cuerpo())

    assert respuesta.status_code == 403


def test_el_negocio_configura_lo_suyo(cliente_sin_llave, sesion, cuenta_del_negocio, negocio):
    """Su ticket sí: administra su propio negocio."""
    entrar(cliente_sin_llave, "chifa@correo.pe")

    respuesta = cliente_sin_llave.put(
        f"{BASE}/negocios/{negocio.ruc}/ticket",
        json={"ancho_mm": 80, "pie": ["Gracias"]},
    )

    assert respuesta.status_code == 200


def test_el_negocio_no_configura_el_de_otro(
    cliente_sin_llave,
    sesion,
    cuenta_del_negocio,
    otro_negocio,  # noqa: F811
):
    entrar(cliente_sin_llave, "chifa@correo.pe")

    respuesta = cliente_sin_llave.put(
        f"{BASE}/negocios/{otro_negocio.ruc}/ticket",
        json={"ancho_mm": 80, "pie": ["Gracias"]},
    )

    assert respuesta.status_code == 404


def test_el_negocio_no_cambia_su_propia_tasa(
    cliente_sin_llave, sesion, cuenta_del_negocio, negocio
):
    """La tasa la fija MINAT: la determina el régimen, no quien cobra.

    Un dueño de negocio administra su ticket y su certificado, pero la tasa
    de IGV se le niega: bajársela sería subfacturar. Es lo único de
    "configurar el negocio" reservado a MINAT.
    """
    entrar(cliente_sin_llave, "chifa@correo.pe")

    respuesta = cliente_sin_llave.put(
        f"{BASE}/negocios/{negocio.ruc}/tasa-igv", json={"tasa_igv": "10.50"}
    )

    assert respuesta.status_code == 403


def test_una_cuenta_de_negocio_no_crea_cuentas(cliente_sin_llave, sesion, cuenta_del_negocio):
    entrar(cliente_sin_llave, "chifa@correo.pe")

    respuesta = cliente_sin_llave.post(
        f"{SES}/usuarios",
        json={"correo": "otro@x.pe", "nombre": "Otro", "contrasena": "una frase larga"},
    )

    assert respuesta.status_code == 403


def test_una_base_vieja_se_repara_sola_al_arrancar(tmp_path):
    """El fallo real que reportó el usuario: 500 «Internal Server Error».

    Una instalación de escritorio creada por una versión anterior no tenía
    la columna `negocio_id`. `create_all` no agrega columnas a tablas que ya
    existen, así que al abrir la versión nueva todo reventaba. `crear_tablas`
    ahora reconcilia las columnas que falten; esto lo fija.
    """
    import sqlite3

    from sqlalchemy import create_engine

    from app.core import database as bd

    archivo = tmp_path / "vieja.db"
    motor_viejo = bd.motor
    fabrica_vieja = bd.SesionLocal
    try:
        bd.motor = create_engine(f"sqlite:///{archivo}", connect_args={"check_same_thread": False})
        bd.SesionLocal.configure(bind=bd.motor)
        bd.crear_tablas()  # crea todo, con negocio_id

        # Envejecer la base: dejar usuarios SIN negocio_id, como una v. previa.
        con = sqlite3.connect(archivo)
        con.executescript(
            "CREATE TABLE u2 AS SELECT id, correo, nombre, contrasena_hash, rol, activo "
            "FROM usuarios; DROP TABLE usuarios; ALTER TABLE u2 RENAME TO usuarios;"
        )
        con.commit()
        cols = {r[1] for r in con.execute("PRAGMA table_info(usuarios)")}
        con.close()
        assert "negocio_id" not in cols, "la base quedó vieja, como la del usuario"

        bd.crear_tablas()  # arrancar de nuevo: debe repararla

        con = sqlite3.connect(archivo)
        cols = {r[1] for r in con.execute("PRAGMA table_info(usuarios)")}
        con.close()
        assert "negocio_id" in cols, "al arrancar, la columna se agrega sola"
    finally:
        bd.motor.dispose()
        bd.motor = motor_viejo
        bd.SesionLocal.configure(bind=motor_viejo)
        fabrica_vieja.configure(bind=motor_viejo)
