"""El certificado digital visto desde el negocio, no desde MINAT.

Esto recorre el camino que hace un dueño de local: entra a SU consola con su
usuario, sube su .pfx y queda listo para emitir. Se prueba con sesión de
persona -no con la llave de administración- justamente porque lo que hay que
demostrar es que el dueño del negocio puede hacerlo **solo**, sin que MINAT
tenga que entrar por él.

Lo otro que se cuida acá es lo que NO debe pasar: que entre un certificado de
otro contribuyente. Si eso se colara, el negocio emitiría y SUNAT le
rechazaría todo, y el error aparecería lejísimos de su causa.
"""

import base64

import pytest

from scripts.certificado_pruebas import crear_certificado_autofirmado
from tests.test_maestro import admin, otro_negocio  # noqa: F401  (fixtures del maestro)

SES = "/api/v1/sesion"
BASE_M = "/api/v1/maestro"

RUC = "20131312955"
USUARIO = "cuatrodragones"
CLAVE = "cuatro dragones puno"
CLAVE_CERT = "demo"


def _pfx(ruc=RUC, clave=CLAVE_CERT, dias=365) -> str:
    """Un .pfx en base64, tal como lo manda el navegador."""
    crudo = crear_certificado_autofirmado(ruc=ruc, password=clave, dias_vigencia=dias)
    return base64.b64encode(crudo).decode()


@pytest.fixture
def local(admin, sesion, cliente_sin_llave):  # noqa: F811
    """Un negocio instalado y funcionando, pero SIN certificado propio.

    Es el punto de partida real: el paquete de instalación puede ir sin
    certificado -porque el local todavía no lo tenía- y entonces hay que
    cargárselo después.
    """
    token = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": RUC,
            "razon_social": "CHIFA CUATRO DRAGONES SAC",
            "usuario": USUARIO,
            "nombre": "Jheny",
            "clave": CLAVE,
        },
    ).json()["token"]
    cliente_sin_llave.post(f"{SES}/activar", json={"token": token})
    entrada = cliente_sin_llave.post(SES, json={"correo": USUARIO, "contrasena": CLAVE})
    assert entrada.status_code == 200, entrada.text
    assert entrada.json()["usuario"]["rol"] == "negocio"
    return cliente_sin_llave


# --- el camino feliz -------------------------------------------------------


def test_el_negocio_arranca_sin_certificado_y_lo_dice(local):
    """Sin certificado, la ficha no inventa nada y la lista lo marca."""
    ficha = local.get(f"{BASE_M}/negocios/{RUC}")
    assert ficha.status_code == 200
    datos = ficha.json()["ficha"]
    assert datos["certificado"] is None
    assert datos["produccion"]["certificado_ok"] is False


def test_el_dueno_del_negocio_carga_su_propio_certificado(local):
    """El paso central del manual: lo sube él, con su sesión, sin MINAT."""
    r = local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(), "certificado_password": CLAVE_CERT},
    )
    assert r.status_code == 200, r.text
    # La respuesta del PUT no es la ficha: contesta con el certificado que
    # acaba de guardar, para poder mostrar el titular y el vencimiento.
    cert = r.json()["certificado"]
    assert cert["dias_restantes"] > 0
    assert cert["vence"]


def test_despues_de_cargarlo_la_ficha_lo_muestra(local):
    """Que la respuesta diga 200 no basta: tiene que verse en la ficha."""
    local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(), "certificado_password": CLAVE_CERT},
    )
    datos = local.get(f"{BASE_M}/negocios/{RUC}").json()["ficha"]
    assert datos["certificado"] is not None
    assert datos["produccion"]["certificado_ok"] is True


def test_renovar_reemplaza_al_anterior(local):
    """Cargar el segundo no duplica ni falla: pisa al primero."""
    local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(dias=30), "certificado_password": CLAVE_CERT},
    )
    primero = local.get(f"{BASE_M}/negocios/{RUC}").json()["ficha"]["certificado"]

    r = local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(dias=400), "certificado_password": CLAVE_CERT},
    )
    assert r.status_code == 200
    segundo = local.get(f"{BASE_M}/negocios/{RUC}").json()["ficha"]["certificado"]
    assert segundo["dias_restantes"] > primero["dias_restantes"]


# --- lo que tiene que rebotar ---------------------------------------------


def test_con_la_clave_equivocada_no_entra(local):
    """El error más común de todos. Tiene que decir que es la contraseña."""
    r = local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(), "certificado_password": "no-es-esa"},
    )
    assert r.status_code == 422
    assert "contraseña" in r.json()["detail"]


def test_el_certificado_de_otro_ruc_no_entra(local):
    """Lo caro de dejarlo pasar: SUNAT rechazaría todo lo que emita."""
    r = local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(ruc="20987654321"), "certificado_password": CLAVE_CERT},
    )
    assert r.status_code == 422
    detalle = r.json()["detail"]
    assert RUC in detalle
    assert "20987654321" in detalle  # dice de quién ES el archivo que subiste


def test_un_certificado_vencido_no_entra(local):
    """Cargar uno vencido no arregla nada, así que se rechaza en el momento."""
    r = local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(dias=-10), "certificado_password": CLAVE_CERT},
    )
    assert r.status_code == 422
    assert "venció" in r.json()["detail"]


def test_un_rechazo_no_deja_al_negocio_sin_el_que_tenia(local):
    """Lo que más duele: perder el bueno por intentar cargar uno malo.

    El certificado se comprueba en memoria y solo se escribe si pasa todo,
    así que un intento fallido tiene que dejar el anterior intacto.
    """
    local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(), "certificado_password": CLAVE_CERT},
    )
    antes = local.get(f"{BASE_M}/negocios/{RUC}").json()["ficha"]["certificado"]

    local.put(
        f"{BASE_M}/negocios/{RUC}/certificado",
        json={"certificado_base64": _pfx(ruc="20987654321"), "certificado_password": CLAVE_CERT},
    )

    despues = local.get(f"{BASE_M}/negocios/{RUC}").json()["ficha"]
    assert despues["certificado"] == antes
    assert despues["produccion"]["certificado_ok"] is True


def test_el_negocio_no_puede_tocar_el_certificado_de_otro(local, otro_negocio):  # noqa: F811
    """Su alcance es SU negocio. Ni leyendo ni escribiendo sale de ahí."""
    r = local.put(
        f"{BASE_M}/negocios/{otro_negocio.ruc}/certificado",
        json={"certificado_base64": _pfx(ruc=otro_negocio.ruc), "certificado_password": CLAVE_CERT},
    )
    assert r.status_code in (403, 404)
