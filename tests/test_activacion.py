"""La activación: quién puede ser el maestro de una instalación.

El punto de todo esto: que el negocio que instala MINAT NO se vuelva dueño.
Una instalación sin cuentas está bloqueada, y solo un código firmado por
MINAT -que el negocio no puede fabricar- crea la cuenta maestra. Lo demás
(las cuentas de los negocios) se crea desde adentro, con sesión.
"""

import pytest

from scripts.generar_activacion import generar
from tests.test_maestro import admin  # noqa: F401  (fixture del maestro)

SES = "/api/v1/sesion"
CLAVE = "cuatro dragones puno"


def _codigo(correo="jefe@minat.pe", clave=CLAVE):
    return generar(correo, "Jefe", clave)


def test_una_instalacion_nueva_no_esta_activada(cliente_sin_llave, sesion):
    r = cliente_sin_llave.get(f"{SES}/estado")
    assert r.status_code == 200
    assert r.json()["activada"] is False


def test_el_codigo_firmado_crea_el_maestro_y_entra(cliente_sin_llave, sesion):
    r = cliente_sin_llave.post(f"{SES}/activar", json={"token": _codigo()})
    assert r.status_code == 200
    assert r.json()["correo"] == "jefe@minat.pe"

    # Ahora la instalación está activada y el maestro puede entrar.
    assert cliente_sin_llave.get(f"{SES}/estado").json()["activada"] is True
    entrada = cliente_sin_llave.post(SES, json={"correo": "jefe@minat.pe", "contrasena": CLAVE})
    assert entrada.status_code == 200


def test_un_codigo_inventado_no_activa(cliente_sin_llave, sesion):
    r = cliente_sin_llave.post(f"{SES}/activar", json={"token": "MINATACT1.trucho.trucho"})
    assert r.status_code == 400


def test_no_se_puede_activar_dos_veces(cliente_sin_llave, sesion):
    cliente_sin_llave.post(f"{SES}/activar", json={"token": _codigo()})
    # Segundo intento: ya hay dueño, no es una puerta abierta.
    r = cliente_sin_llave.post(f"{SES}/activar", json={"token": _codigo("otro@minat.pe")})
    assert r.status_code == 400


def test_el_maestro_creado_es_dueno_de_minat(cliente_sin_llave, sesion):
    from sqlalchemy import select

    from app.core.usuarios import Usuario

    cliente_sin_llave.post(f"{SES}/activar", json={"token": _codigo()})
    u = sesion.scalar(select(Usuario).where(Usuario.correo == "jefe@minat.pe"))
    assert u.rol == "dueno"
    assert u.negocio_id is None  # el maestro no está atado a un negocio: ve todo


@pytest.mark.parametrize("token", ["", "  ", "no-es-un-codigo", "MINATACT1.solouno"])
def test_codigos_mal_formados_se_rechazan(cliente_sin_llave, sesion, token):
    r = cliente_sin_llave.post(f"{SES}/activar", json={"token": token})
    assert r.status_code in (400, 422)


# --- panel maestro: generar códigos desde la consola -----------------------

BASE_M = "/api/v1/maestro"


def test_el_taller_puede_firmar_con_la_llave_presente(admin, sesion):  # noqa: F811
    d = admin.get(f"{BASE_M}/taller").json()
    assert d["es_maestro"] is True
    assert d["puede_firmar"] is True  # en las pruebas la llave está presente


def test_el_maestro_genera_un_codigo_de_activacion_usable(admin, sesion, cliente_sin_llave):  # noqa: F811
    r = admin.post(
        f"{BASE_M}/generar/activacion",
        json={"correo": "nuevo@negocio.pe", "nombre": "Nuevo", "clave": "cuatro dragones puno"},
    )
    assert r.status_code == 200
    token = r.json()["token"]
    # Y ese código activa de verdad una instalación fresca.
    act = cliente_sin_llave.post("/api/v1/sesion/activar", json={"token": token})
    assert act.status_code == 200


def test_el_maestro_genera_una_licencia(admin, sesion):  # noqa: F811
    r = admin.post(f"{BASE_M}/generar/licencia", json={"ruc": "20131312955", "meses": 3})
    assert r.status_code == 200
    assert r.json()["token"].startswith("MINATLIC1.")


def test_un_identificador_invalido_no_genera_activacion(admin, sesion):  # noqa: F811
    # Con espacios no vale ni como correo ni como usuario.
    r = admin.post(
        f"{BASE_M}/generar/activacion",
        json={"correo": "con espacio", "nombre": "X", "clave": "cuatro dragones puno"},
    )
    assert r.status_code == 400


# --- código de negocio: crea el negocio y su dueño (login por usuario) ------


def test_el_maestro_genera_codigo_de_negocio(admin, sesion):  # noqa: F811
    r = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": "20131312955",
            "razon_social": "CHIFA CUATRO DRAGONES SAC",
            "usuario": "cuatrodragones",
            "nombre": "Dueño",
            "clave": "cuatro dragones puno",
        },
    )
    assert r.status_code == 200
    assert r.json()["token"].startswith("MINATNEG1.")


def test_el_codigo_de_negocio_crea_dueno_de_negocio_y_entra(admin, sesion, cliente_sin_llave):  # noqa: F811
    token = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": "20131312955",
            "razon_social": "CHIFA CUATRO DRAGONES SAC",
            "usuario": "cuatrodragones",
            "nombre": "Dueño",
            "clave": "cuatro dragones puno",
        },
    ).json()["token"]

    # Instalación fresca: se pega el código y queda listo.
    act = cliente_sin_llave.post(f"{SES}/activar", json={"token": token})
    assert act.status_code == 200
    assert act.json()["correo"] == "cuatrodragones"

    # Entra POR USUARIO (no correo).
    entrada = cliente_sin_llave.post(
        SES, json={"correo": "cuatrodragones", "contrasena": "cuatro dragones puno"}
    )
    assert entrada.status_code == 200
    # Y es dueño del NEGOCIO, no de MINAT.
    yo = entrada.json()["usuario"]
    assert yo["rol"] == "negocio"


def test_el_dueno_del_negocio_no_es_dueno_de_minat(admin, sesion, cliente_sin_llave):  # noqa: F811
    from sqlalchemy import select

    from app.core.usuarios import Usuario

    token = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": "20131312955",
            "razon_social": "X SAC",
            "usuario": "duenonegocio",
            "clave": "cuatro dragones puno",
        },
    ).json()["token"]
    cliente_sin_llave.post(f"{SES}/activar", json={"token": token})

    u = sesion.scalar(select(Usuario).where(Usuario.correo == "duenonegocio"))
    assert u.rol == "negocio"
    assert u.negocio_id is not None  # atado a su negocio, no ve todo


# --- el paquete completo: certificado y configuración que viajan -----------


def _pfx(ruc="20131312955", clave="demo"):
    import base64

    from scripts.certificado_pruebas import crear_certificado_autofirmado

    return base64.b64encode(crear_certificado_autofirmado(ruc=ruc, password=clave)).decode()


def test_el_paquete_instala_el_certificado_en_la_maquina_nueva(
    admin,  # noqa: F811 - fixture compartido con tests.test_maestro
    sesion,
    cliente_sin_llave,
):
    """El local no carga nada a mano: su certificado viaja dentro."""
    from sqlalchemy import select

    from app.negocios.modelos import Negocio

    token = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": "20131312955",
            "razon_social": "CHIFA CUATRO DRAGONES SAC",
            "usuario": "cuatrodragones",
            "clave": "cuatro dragones puno",
            "certificado_base64": _pfx(),
            "certificado_password": "demo",
        },
    ).json()["token"]

    assert cliente_sin_llave.post(f"{SES}/activar", json={"token": token}).status_code == 200

    n = sesion.scalar(select(Negocio).where(Negocio.ruc == "20131312955"))
    assert n.certificado_ruta  # quedó instalado
    assert n.certificado_password == "demo"
    assert n.interfaz == "restaurante"


def test_la_configuracion_del_maestro_viaja_en_el_paquete(
    admin,  # noqa: F811 - fixture compartido con tests.test_maestro
    sesion,
    cliente_sin_llave,
    monkeypatch,
):
    """El token de consulta llega puesto: nadie lo configura en el local."""
    from app.core import entorno
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "MINAT_RUC_API_URL", "https://api.decolecta.com/v1/sunat/ruc/full"
    )
    monkeypatch.setattr(settings, "MINAT_RUC_API_TOKEN", "sk_del_maestro")
    # No escribir el .env real durante la prueba.
    monkeypatch.setattr(
        entorno,
        "guardar",
        lambda valores, **k: [
            setattr(settings, c, v) for c, v in valores.items() if hasattr(settings, c)
        ],
    )

    token = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": "20131312955",
            "razon_social": "X SAC",
            "usuario": "duenox",
            "clave": "cuatro dragones puno",
        },
    ).json()["token"]
    monkeypatch.setattr(settings, "MINAT_RUC_API_TOKEN", "")  # la maquina nueva, sin token

    cliente_sin_llave.post(f"{SES}/activar", json={"token": token})

    assert settings.MINAT_RUC_API_TOKEN == "sk_del_maestro"


def test_un_paquete_no_puede_cambiar_la_llave_maestra(sesion):
    """Lista blanca: un paquete configura lo suyo, no toca los secretos."""
    from app.core import entorno

    colado = entorno.filtrar_lo_que_viaja(
        {
            "MINAT_RUC_API_TOKEN": "sk_ok",
            "MINAT_LLAVE_MAESTRA": "intento-de-robo",
            "DATABASE_URL": "sqlite:///otra.db",
        }
    )

    assert colado == {"MINAT_RUC_API_TOKEN": "sk_ok"}


def test_un_certificado_de_otro_ruc_no_se_empaqueta(admin, sesion):  # noqa: F811
    """Se valida al generar, no en la máquina del negocio."""
    r = admin.post(
        f"{BASE_M}/generar/negocio",
        json={
            "ruc": "20131312955",
            "razon_social": "X SAC",
            "usuario": "duenoy",
            "clave": "cuatro dragones puno",
            "certificado_base64": _pfx(ruc="20999999999"),
            "certificado_password": "demo",
        },
    )
    assert r.status_code == 422


def test_la_url_de_updates_viaja_alcanzable_no_como_localhost(monkeypatch):
    """Mandar `127.0.0.1` a otra máquina la haría apuntar a sí misma."""
    from app.core import entorno, red
    from app.core.config import settings

    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_URL", "http://127.0.0.1:9000")
    monkeypatch.setattr(red, "ip_de_la_red", lambda: "192.168.1.36")

    assert entorno.config_que_viaja()["MINAT_ACTUALIZACION_URL"] == "http://192.168.1.36:9000"


def test_sin_red_no_se_manda_una_url_inservible(monkeypatch):
    """Mejor no mandar nada que mandar una dirección que no responde."""
    from app.core import entorno, red
    from app.core.config import settings

    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_URL", "http://localhost:9000")
    monkeypatch.setattr(red, "ip_de_la_red", lambda: None)

    assert "MINAT_ACTUALIZACION_URL" not in entorno.config_que_viaja()


def test_el_dueno_del_negocio_puede_apuntar_su_origen_de_updates(
    cliente_sin_llave, sesion, negocio, monkeypatch
):
    """Sin esto, un local sin origen quedaba sin poder actualizarse nunca.

    Es seguro que lo haga él: los paquetes van firmados, así que de otra
    dirección solo puede venir un update legítimo de MINAT, o ninguno.
    """
    from app.core import entorno
    from app.core.config import settings
    from app.core.usuarios import Rol, crear_usuario

    guardado = {}
    monkeypatch.setattr(entorno, "guardar", lambda v, **k: guardado.update(v))
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_URL", "")
    clave = "cuatro dragones puno"
    crear_usuario(
        sesion,
        correo="chifa@correo.pe",
        nombre="Chifa",
        contrasena=clave,
        rol=Rol.NEGOCIO,
        negocio_id=negocio.id,
    )
    cliente_sin_llave.post(SES, json={"correo": "chifa@correo.pe", "contrasena": clave})

    r = cliente_sin_llave.put(
        f"{BASE_M}/actualizacion/fuente", json={"origen": "http://192.168.1.36:9000"}
    )

    assert r.status_code == 200
    assert guardado["MINAT_ACTUALIZACION_URL"] == "http://192.168.1.36:9000"


def test_una_direccion_sin_http_se_rechaza(admin, sesion):  # noqa: F811
    r = admin.put(f"{BASE_M}/actualizacion/fuente", json={"origen": "no es ni repo ni direccion"})
    assert r.status_code == 400


def test_el_origen_acepta_un_repo_de_github(admin, sesion, monkeypatch):  # noqa: F811
    """Un solo campo para las dos formas: quien lo llena no distingue."""
    from app.core import entorno

    guardado = {}
    monkeypatch.setattr(entorno, "guardar", lambda v, **k: guardado.update(v))

    r = admin.put(f"{BASE_M}/actualizacion/fuente", json={"origen": "kimonobob/MINAT"})

    assert r.status_code == 200
    assert guardado["MINAT_REPO_ACTUALIZACIONES"] == "kimonobob/MINAT"
    assert guardado["MINAT_ACTUALIZACION_URL"] == ""  # no quedan las dos puestas
