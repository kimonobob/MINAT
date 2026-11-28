"""En producción, quien administra desde MINAT entra con segundo factor.

Esa cuenta ve certificados y Claves SOL de los negocios: una contraseña
filtrada no debería alcanzar (auditoría, AUD-07). Al local no se le exige,
ni en producción, y en beta no se le exige a nadie.
"""

import pytest

from app.core import dos_pasos, usuarios
from app.core.config import settings
from app.core.usuarios import Rol, crear_usuario
from tests.test_cuentas_negocio import CLAVE, SES, entrar

BASE = "/api/v1/maestro"


@pytest.fixture
def en_produccion(monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")


def _cuenta(sesion, rol, negocio=None, correo="eddy@minat.pe"):
    return crear_usuario(
        sesion,
        correo=correo,
        nombre="Alguien",
        contrasena=CLAVE,
        rol=rol,
        negocio_id=negocio.id if negocio else None,
    )


def test_el_dueno_de_minat_sin_segundo_factor_no_ve_el_panel(
    cliente_sin_llave, sesion, en_produccion
):
    _cuenta(sesion, Rol.DUENO)
    entrar(cliente_sin_llave, "eddy@minat.pe", CLAVE)

    yo = cliente_sin_llave.get(f"{SES}/yo").json()["usuario"]
    assert yo["debe_activar_2fa"] is True
    panel = cliente_sin_llave.get(f"{BASE}/negocios")
    assert panel.status_code == 403
    assert "segundo factor" in panel.json()["detail"]


def test_con_el_segundo_factor_activo_entra(cliente_sin_llave, sesion, en_produccion):
    cuenta = _cuenta(sesion, Rol.DUENO)
    alta = usuarios.iniciar_dos_pasos(sesion, cuenta)
    usuarios.confirmar_dos_pasos(
        sesion, cuenta, dos_pasos.codigo_de(alta.secreto, dos_pasos.paso_actual())
    )

    assert cuenta.debe_activar_2fa is False


def test_en_beta_no_se_exige(sesion, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    assert _cuenta(sesion, Rol.DUENO).debe_activar_2fa is False


def test_al_local_no_se_le_exige_ni_en_produccion(sesion, negocio, en_produccion):
    cuenta = _cuenta(sesion, Rol.NEGOCIO, negocio, correo="chifa@correo.pe")
    assert cuenta.debe_activar_2fa is False


def test_el_contador_de_minat_no_administra_y_no_se_le_exige(sesion, en_produccion):
    assert _cuenta(sesion, Rol.CONTADOR).debe_activar_2fa is False
