"""La interfaz que MINAT le enlaza a un negocio.

El dueño de un chifa no elige su sistema de un menú: MINAT se lo diseña y
se lo ENLAZA. Lo que se prueba acá es ese enlace -que solo MINAT lo hace,
que el negocio ve el suyo y no el catálogo entero- y la conexión, que es lo
que deja abrir la caja "ya lista" sin pegar la llave a mano: MINAT le
entrega su llave por una petición autenticada, no por la URL.
"""

import pytest

from app.core import dos_pasos, usuarios
from app.core.usuarios import Rol, crear_usuario
from tests.test_maestro import BASE, admin, otro_negocio  # noqa: F401  (fixtures)

SES = "/api/v1/sesion"
CLAVE = "cuatro dragones puno"
_SECRETO = {}


@pytest.fixture
def cuenta_del_negocio(sesion, negocio):
    """Dueño del negocio, con 2FA ya activo (obligatorio para negocios)."""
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
    _SECRETO["chifa@correo.pe"] = alta.secreto
    return u


def entrar(cliente, correo, contrasena=CLAVE):
    cuerpo = {"correo": correo, "contrasena": contrasena}
    secreto = _SECRETO.get(correo)
    if secreto:
        cuerpo["codigo"] = dos_pasos.codigo_de(secreto, dos_pasos.paso_actual() + 1)
    return cliente.post(SES, json=cuerpo)


# --- el catálogo -----------------------------------------------------------


def test_el_catalogo_trae_el_restaurante(admin):  # noqa: F811
    datos = admin.get(f"{BASE}/interfaces").json()
    claves = {i["clave"] for i in datos["interfaces"]}
    assert "restaurante" in claves


# --- asignar ---------------------------------------------------------------


def test_minat_enlaza_la_interfaz(admin, sesion, negocio):  # noqa: F811
    r = admin.put(f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": "restaurante"})

    assert r.status_code == 200
    assert r.json()["interfaz"]["clave"] == "restaurante"
    # Y queda en la ficha, que es de donde la lee el panel del dueño.
    ficha = admin.get(f"{BASE}/negocios/{negocio.ruc}").json()["ficha"]
    assert ficha["interfaz"]["clave"] == "restaurante"


def test_una_interfaz_inventada_no_se_enlaza(admin, sesion, negocio):  # noqa: F811
    r = admin.put(f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": "nave-espacial"})
    assert r.status_code == 400


def test_se_puede_quitar_la_interfaz(admin, sesion, negocio):  # noqa: F811
    admin.put(f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": "restaurante"})
    r = admin.put(f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": None})
    assert r.status_code == 200
    assert r.json()["interfaz"] is None


def test_el_negocio_no_se_enlaza_la_interfaz_a_si_mismo(
    cliente_sin_llave, sesion, cuenta_del_negocio, negocio
):
    """Asignar es de MINAT: el catálogo son productos del proveedor."""
    entrar(cliente_sin_llave, "chifa@correo.pe")
    r = cliente_sin_llave.put(
        f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": "restaurante"}
    )
    assert r.status_code == 403


# --- conexión (la llave para abrir la caja) --------------------------------


def test_la_conexion_entrega_la_llave_para_abrir_la_caja(admin, sesion, negocio):  # noqa: F811
    """Con interfaz enlazada, MINAT devuelve la llave descifrada.

    Es lo que deja que el dueño abra su caja ya conectada: la llave viaja
    por el cuerpo de una petición autenticada, no por la URL.
    """
    admin.put(f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": "restaurante"})

    c = admin.get(f"{BASE}/negocios/{negocio.ruc}/conexion").json()

    assert c["ruc"] == negocio.ruc
    assert c["llave"] and c["llave"].startswith("minat_")
    assert c["interfaz"]["clave"] == "restaurante"


def test_sin_interfaz_no_hay_conexion(admin, sesion, negocio):  # noqa: F811
    """Sin sistema enlazado no hay nada que abrir: 409, no una llave suelta."""
    r = admin.get(f"{BASE}/negocios/{negocio.ruc}/conexion")
    assert r.status_code == 409


def test_el_dueno_obtiene_la_conexion_de_su_negocio(
    cliente_sin_llave,
    admin,  # noqa: F811 - fixture compartido con tests.test_maestro
    sesion,
    cuenta_del_negocio,
    negocio,
):
    """El dueño abre SU caja: la conexión de su propio negocio sí la ve."""
    admin.put(f"{BASE}/negocios/{negocio.ruc}/interfaz", json={"interfaz": "restaurante"})
    entrar(cliente_sin_llave, "chifa@correo.pe")

    c = cliente_sin_llave.get(f"{BASE}/negocios/{negocio.ruc}/conexion")

    assert c.status_code == 200
    assert c.json()["llave"].startswith("minat_")


def test_el_qr_trae_el_enlace_de_red(admin, sesion, negocio, monkeypatch):  # noqa: F811
    """El QR que se muestra en la PC para que la tablet entre sin teclear.

    Se fija la IP de red (en las pruebas no hay wifi) y se comprueba que
    sale una imagen SVG: el enlace correcto viaja dentro del código.
    """
    from app.api.routes import maestro

    monkeypatch.setattr(
        maestro,
        "_enlace_de_red_a_la_interfaz",
        lambda *a, **k: "http://192.168.1.36:8000/local/?ruc=" + negocio.ruc,
    )

    r = admin.get(f"{BASE}/negocios/{negocio.ruc}/qr")

    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in r.content


def test_sin_red_el_qr_avisa(admin, sesion, negocio, monkeypatch):  # noqa: F811
    """Sin wifi no hay dirección que poner en el QR: 409, no una imagen rota."""
    from app.core import red

    monkeypatch.setattr(red, "ip_de_la_red", lambda: None)

    r = admin.get(f"{BASE}/negocios/{negocio.ruc}/qr")

    assert r.status_code == 409


# --- ver credenciales (modo sudo) -----------------------------------------


def test_el_dueno_ve_sus_credenciales_con_su_contrasena(
    cliente_sin_llave, sesion, cuenta_del_negocio, negocio
):
    """Con la contraseña correcta, destapa la llave de la caja."""
    entrar(cliente_sin_llave, "chifa@correo.pe")

    r = cliente_sin_llave.post(
        f"{BASE}/negocios/{negocio.ruc}/secretos", json={"contrasena": CLAVE}
    )

    assert r.status_code == 200
    assert r.json()["llave"].startswith("minat_")


def test_sin_la_contrasena_no_se_destapa_nada(
    cliente_sin_llave, sesion, cuenta_del_negocio, negocio
):
    """Tener la sesión abierta no basta: hay que volver a probar quién eres."""
    entrar(cliente_sin_llave, "chifa@correo.pe")

    r = cliente_sin_llave.post(
        f"{BASE}/negocios/{negocio.ruc}/secretos", json={"contrasena": "no es mi clave"}
    )

    assert r.status_code == 401


def test_la_llave_de_administracion_no_destapa_secretos(admin, sesion, negocio):  # noqa: F811
    """La llave de administración no tiene persona ni contraseña detrás.

    Sirve para guiones y emergencias, pero destapar credenciales exige
    demostrar que hay alguien, y esa puerta no lo hace: 403.
    """
    r = admin.post(f"{BASE}/negocios/{negocio.ruc}/secretos", json={"contrasena": "lo que sea"})

    assert r.status_code == 403


def test_ver_credenciales_queda_anotado(cliente_sin_llave, sesion, cuenta_del_negocio, negocio):
    """Mirar un secreto es un evento del registro, no una consulta muda."""
    from app.negocios.accesos import Accion, accesos_de

    entrar(cliente_sin_llave, "chifa@correo.pe")
    cliente_sin_llave.post(f"{BASE}/negocios/{negocio.ruc}/secretos", json={"contrasena": CLAVE})

    acciones = {a.accion for a in accesos_de(sesion, negocio)}
    assert Accion.VER_SECRETOS in acciones


# --- administración post-alta: Clave SOL, certificado, rotar --------------


def test_cargar_la_clave_sol_despues_del_alta(admin, sesion, negocio):  # noqa: F811
    """Un negocio puede recibir su Clave SOL cuando pasa a producción."""
    r = admin.put(
        f"{BASE}/negocios/{negocio.ruc}/clave-sol",
        json={"sunat_usuario": "MODDATOS", "sunat_password": "clavesol123"},
    )

    assert r.status_code == 200
    sesion.refresh(negocio)
    assert negocio.sunat_usuario == "MODDATOS"
    assert negocio.sunat_password == "clavesol123"  # la propiedad la descifra


def test_renovar_el_certificado_de_un_negocio(admin, sesion, negocio):  # noqa: F811
    """El caso que hoy no existía: cambiar el .pfx sin recrear el negocio."""
    import base64

    from scripts.certificado_pruebas import crear_certificado_autofirmado

    pfx = base64.b64encode(
        crear_certificado_autofirmado(ruc=negocio.ruc, password="nueva")
    ).decode()

    r = admin.put(
        f"{BASE}/negocios/{negocio.ruc}/certificado",
        json={"certificado_base64": pfx, "certificado_password": "nueva"},
    )

    assert r.status_code == 200
    assert r.json()["certificado"]["vence"]
    sesion.refresh(negocio)
    assert negocio.certificado_password == "nueva"


def test_un_certificado_de_otro_ruc_no_se_acepta(admin, sesion, negocio):  # noqa: F811
    """La misma defensa del alta: el .pfx tiene que ser de ESTE RUC."""
    import base64

    from scripts.certificado_pruebas import crear_certificado_autofirmado

    ajeno = base64.b64encode(
        crear_certificado_autofirmado(ruc="20999999999", password="x")
    ).decode()

    r = admin.put(
        f"{BASE}/negocios/{negocio.ruc}/certificado",
        json={"certificado_base64": ajeno, "certificado_password": "x"},
    )

    assert r.status_code == 422


def test_la_ficha_dice_que_falta_para_produccion(admin, sesion, negocio):  # noqa: F811
    """El checklist: sin Clave SOL, no está listo; con ella, avanza."""
    antes = admin.get(f"{BASE}/negocios/{negocio.ruc}").json()["ficha"]["produccion"]
    assert antes["clave_sol_ok"] is False

    admin.put(
        f"{BASE}/negocios/{negocio.ruc}/clave-sol",
        json={"sunat_usuario": "MODDATOS", "sunat_password": "clavesol123"},
    )

    despues = admin.get(f"{BASE}/negocios/{negocio.ruc}").json()["ficha"]["produccion"]
    assert despues["clave_sol_ok"] is True


def test_la_llave_se_guarda_cifrada_en_reposo(sesion, negocio):
    """La copia para reconectar no queda en claro en la base."""
    from app.core import secretos

    if not secretos.hay_llave():
        pytest.skip("sin llave maestra, los secretos quedan en claro a propósito")
    assert secretos.esta_cifrado(negocio.llave_cifrada)
    assert negocio.llave.startswith("minat_")  # la propiedad la descifra


# --- configurar el autocompletado (token de Decolecta) ---------------------


def test_el_maestro_configura_la_consulta_de_ruc(admin, sesion, monkeypatch):  # noqa: F811
    """El maestro pega su token y el autocompletado queda activo, en caliente."""
    from app.api.routes import maestro
    from app.core.config import settings

    monkeypatch.setattr(maestro, "_persistir_en_env", lambda valores: None)
    monkeypatch.setattr(settings, "MINAT_RUC_API_URL", "")

    r = admin.put(f"{BASE}/consulta", json={"token": "sk_de_prueba"})

    assert r.status_code == 200
    assert r.json()["hay_servicio"] is True
    assert settings.MINAT_RUC_API_TOKEN == "sk_de_prueba"


def test_un_negocio_no_configura_la_consulta(
    cliente_sin_llave, sesion, cuenta_del_negocio, monkeypatch
):
    """Configurar el servicio es de MINAT, no del negocio."""
    from app.api.routes import maestro

    monkeypatch.setattr(maestro, "_persistir_en_env", lambda valores: None)
    entrar(cliente_sin_llave, "chifa@correo.pe")

    r = cliente_sin_llave.put(f"{BASE}/consulta", json={"token": "sk_x"})

    assert r.status_code == 403
