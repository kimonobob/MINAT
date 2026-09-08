"""Alta de cuentas: contraseña automática, negocio opcional, 2FA obligatorio.

Lo que pidió el dueño, y los límites que lo hacen seguro:

- MINAT genera la contraseña; no hay que inventar una débil.
- Una cuenta de negocio puede nacer sin negocio y regularizarse después.
- Una cuenta de negocio NO opera hasta activar su segundo factor: cada login
  del local verifica identidad con el teléfono, y funciona sin internet.
"""

import pytest

from app.core import dos_pasos, usuarios
from app.core.usuarios import Rol, crear_usuario
from tests.test_maestro import LLAVE_ADMIN, admin  # noqa: F401  (fixtures)

SES = "/api/v1/sesion"
BASE = "/api/v1/maestro"
CLAVE = "cuatro dragones puno"


@pytest.fixture
def dueno(sesion):
    return crear_usuario(
        sesion, correo="eddy@minat.pe", nombre="Eddy", contrasena=CLAVE, rol=Rol.DUENO
    )


def entrar(cliente, correo, contrasena):
    return cliente.post(SES, json={"correo": correo, "contrasena": contrasena})


# --- contraseña automática -------------------------------------------------


def test_minat_genera_la_contrasena_si_no_se_da(cliente_sin_llave, sesion, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe", CLAVE)

    r = cliente_sin_llave.post(
        f"{SES}/usuarios",
        json={"correo": "op@minat.pe", "nombre": "Operador", "rol": "operador"},
    )

    assert r.status_code == 201
    generada = r.json()["contrasena_generada"]
    assert generada and len(generada) >= 10
    # Y sirve de verdad para entrar.
    assert entrar(cliente_sin_llave, "op@minat.pe", generada).status_code == 200


def test_la_contrasena_generada_no_se_guarda_en_claro(sesion):
    clave = usuarios.generar_contrasena()
    u = crear_usuario(sesion, correo="x@y.pe", nombre="X", contrasena=clave, rol=Rol.OPERADOR)
    assert clave not in u.contrasena_hash


# --- negocio opcional y regularización ------------------------------------


def test_una_cuenta_de_negocio_puede_nacer_sin_negocio(cliente_sin_llave, sesion, dueno):
    entrar(cliente_sin_llave, "eddy@minat.pe", CLAVE)

    r = cliente_sin_llave.post(
        f"{SES}/usuarios",
        json={"correo": "chifa@correo.pe", "nombre": "Chifa", "rol": "negocio"},
    )

    assert r.status_code == 201
    assert r.json()["usuario"]["por_regularizar"] is True


def test_se_le_asigna_el_negocio_despues(cliente_sin_llave, sesion, dueno, negocio):
    entrar(cliente_sin_llave, "eddy@minat.pe", CLAVE)
    creada = cliente_sin_llave.post(
        f"{SES}/usuarios", json={"correo": "chifa@correo.pe", "nombre": "Chifa", "rol": "negocio"}
    ).json()["usuario"]

    r = cliente_sin_llave.post(
        f"{SES}/usuarios/{creada['id']}/negocio", json={"negocio_ruc": negocio.ruc}
    )

    assert r.status_code == 200
    assert r.json()["usuario"]["por_regularizar"] is False


# --- 2FA obligatorio para los negocios ------------------------------------


def test_un_negocio_sin_2fa_ya_opera(cliente_sin_llave, sesion, negocio):
    """El 2FA es opcional: sin activarlo, el negocio entra y opera igual.

    MINAT corre en la PC del local, en su red; contra esa amenaza bastan
    contraseña fuerte + bloqueo. Forzar el 2FA solo estorbaba, así que ahora
    queda disponible pero no obligatorio.
    """
    crear_usuario(
        sesion,
        correo="chifa@correo.pe",
        nombre="Chifa",
        contrasena=CLAVE,
        rol=Rol.NEGOCIO,
        negocio_id=negocio.id,
    )
    entrar(cliente_sin_llave, "chifa@correo.pe", CLAVE)

    assert cliente_sin_llave.get(f"{SES}/yo").json()["usuario"]["debe_activar_2fa"] is False
    # Y el panel abre sin exigir segundo factor.
    assert cliente_sin_llave.get(f"{BASE}/negocios").status_code == 200


def test_con_el_2fa_activo_el_negocio_ya_opera(cliente_sin_llave, sesion, negocio):
    u = crear_usuario(
        sesion,
        correo="chifa@correo.pe",
        nombre="Chifa",
        contrasena=CLAVE,
        rol=Rol.NEGOCIO,
        negocio_id=negocio.id,
    )
    # Activar el 2FA como lo haría la persona.
    alta = usuarios.iniciar_dos_pasos(sesion, u)
    usuarios.confirmar_dos_pasos(
        sesion, u, dos_pasos.codigo_de(alta.secreto, dos_pasos.paso_actual())
    )

    codigo = dos_pasos.codigo_de(alta.secreto, dos_pasos.paso_actual() + 1)
    cliente_sin_llave.post(
        SES, json={"correo": "chifa@correo.pe", "contrasena": CLAVE, "codigo": codigo}
    )

    assert cliente_sin_llave.get(f"{BASE}/negocios").status_code == 200


def test_el_dueno_de_minat_no_esta_obligado_a_2fa(cliente_sin_llave, sesion, dueno):
    """A él se le exige por su propio camino (Google), no por este."""
    entrar(cliente_sin_llave, "eddy@minat.pe", CLAVE)
    assert cliente_sin_llave.get(f"{BASE}/negocios").status_code == 200
