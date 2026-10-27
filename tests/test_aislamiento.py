"""Lo que una cuenta no puede hacer, aunque esté bien autenticada.

La autenticación dice quién eres; esto prueba hasta dónde llegas. Las dos
fallas que motivan este archivo se encontraron en la auditoría de MINAT 1.0:

- Las rutas del central usaban la misma puerta que el panel maestro, y esa
  puerta deja pasar a las cuentas de negocio (para que vean SU negocio). Así
  el dueño de un chifa podía listar las instalaciones de todos los locales y
  registrar una nueva, con su llave.
- Configurar el servicio de consulta de RUC/DNI solo pedía ser "de MINAT":
  un contador, que solo mira, podía cambiar el token de la instalación.
"""

import pytest

from app.core.usuarios import Rol, crear_usuario

SES = "/api/v1/sesion"
CENTRAL = "/api/v1/central"
MAESTRO = "/api/v1/maestro"
CLAVE = "una clave larga de prueba"


def _entra(cliente, sesion, rol, negocio_id=None, correo="alguien@prueba.pe"):
    crear_usuario(
        sesion,
        correo=correo,
        nombre="Alguien",
        contrasena=CLAVE,
        rol=rol,
        negocio_id=negocio_id,
    )
    r = cliente.post(SES, json={"correo": correo, "contrasena": CLAVE})
    assert r.status_code == 200, r.text
    return cliente


@pytest.fixture
def cuenta_de_negocio(cliente_sin_llave, sesion, negocio):
    return _entra(cliente_sin_llave, sesion, Rol.NEGOCIO, negocio_id=negocio.id)


@pytest.fixture
def contador(cliente_sin_llave, sesion):
    return _entra(cliente_sin_llave, sesion, Rol.CONTADOR)


@pytest.fixture
def dueno_de_minat(cliente_sin_llave, sesion):
    return _entra(cliente_sin_llave, sesion, Rol.DUENO)


# --- el central es solo de MINAT -------------------------------------------


def test_un_negocio_no_ve_las_instalaciones_de_los_demas(cuenta_de_negocio):
    assert cuenta_de_negocio.get(f"{CENTRAL}/instalaciones").status_code == 403


def test_un_negocio_no_registra_instalaciones(cuenta_de_negocio):
    r = cuenta_de_negocio.post(
        f"{CENTRAL}/instalaciones", json={"nombre": "Local falso", "ruc": "20123456789"}
    )

    assert r.status_code == 403
    assert "llave" not in r.text


def test_un_contador_ve_las_instalaciones_pero_no_registra(contador):
    """Mirar es su trabajo; dar de alta, no."""
    assert contador.get(f"{CENTRAL}/instalaciones").status_code == 200
    r = contador.post(
        f"{CENTRAL}/instalaciones", json={"nombre": "Local nuevo", "ruc": "20123456789"}
    )
    assert r.status_code == 403


def test_el_dueno_de_minat_si_registra(dueno_de_minat):
    r = dueno_de_minat.post(
        f"{CENTRAL}/instalaciones", json={"nombre": "Chifa Puno", "ruc": "20123456789"}
    )

    assert r.status_code == 201
    assert r.json()["llave"]


# --- configurar la instalación pide permiso, no solo ser de MINAT ----------


def test_un_contador_no_cambia_el_token_de_consulta(contador, monkeypatch):
    from app.api.routes import maestro

    escrito = {}
    monkeypatch.setattr(maestro, "_persistir_en_env", lambda v: escrito.update(v))

    r = contador.put(f"{MAESTRO}/consulta", json={"token": "token-de-otro"})

    assert r.status_code == 403
    assert escrito == {}


def test_el_dueno_de_minat_si_cambia_el_token_de_consulta(dueno_de_minat, monkeypatch):
    from app.api.routes import maestro
    from app.core.config import settings

    escrito = {}
    monkeypatch.setattr(maestro, "_persistir_en_env", lambda v: escrito.update(v))
    for clave in ("MINAT_RUC_API_TOKEN", "MINAT_DNI_API_TOKEN", "MINAT_TIPO_CAMBIO_API_TOKEN"):
        monkeypatch.setattr(settings, clave, "")

    r = dueno_de_minat.put(f"{MAESTRO}/consulta", json={"token": "token-propio"})

    assert r.status_code == 200
    assert escrito["MINAT_RUC_API_TOKEN"] == "token-propio"
