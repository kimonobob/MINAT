"""La red del local, cifrada o cerrada. Nunca en claro.

Lo que encontró la auditoría precomercial (MIN-01): la app de escritorio
escuchaba en 0.0.0.0 por HTTP y en modo desarrollo. En el wifi del local, la
contraseña, la cookie de sesión y la llave de la caja viajaban en claro, y
/docs publicaba el mapa entero de la API.

Lo que se fija acá:

- sin pedirlo, MINAT atiende solo a este equipo;
- la red del local se atiende por HTTPS, con un certificado propio que se
  rehace solo cuando cambia la IP, sin que las tablets lo noten;
- fuera de desarrollo, una petición HTTP desde otro equipo se rechaza;
- la cookie de sesión lleva Secure salvo en la ventana de esta misma PC;
- la app de escritorio arranca en modo producción.
"""

import importlib.util
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.core import red, servidor, tls_local
from app.core.config import settings

# La aplicación global se arma al importar app.main, con la configuración de
# ese momento. Importarla acá, antes de que una prueba pase a producción,
# evita que la global nazca en producción por el orden de las pruebas.
from app.main import create_app

# --- el certificado propio -------------------------------------------------


def _alternativos(ruta: Path) -> tuple[set[str], set[str]]:
    certificado = x509.load_pem_x509_certificate(ruta.read_bytes())
    san = certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    return (
        {str(ip) for ip in san.get_values_for_type(x509.IPAddress)},
        set(san.get_values_for_type(x509.DNSName)),
    )


def test_crea_una_autoridad_y_un_certificado_para_las_ip_del_equipo(tmp_path):
    certificado, llave = tls_local.asegurar(tmp_path, ips=["192.168.1.41"], nombres=["caja"])

    ips, nombres = _alternativos(certificado)
    assert {"192.168.1.41", "127.0.0.1"} <= ips
    assert {"caja", "localhost"} <= nombres
    ca = x509.load_pem_x509_certificate((tmp_path / tls_local.CA).read_bytes())
    emitido = x509.load_pem_x509_certificate(certificado.read_bytes())
    assert emitido.issuer == ca.subject
    assert ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert llave.is_file()


def test_si_nada_cambio_no_se_rehace(tmp_path):
    certificado, _ = tls_local.asegurar(tmp_path, ips=["192.168.1.41"], nombres=["caja"])
    antes = certificado.read_bytes()
    tls_local.asegurar(tmp_path, ips=["192.168.1.41"], nombres=["caja"])
    assert certificado.read_bytes() == antes


def test_si_cambia_la_ip_se_rehace_con_la_misma_autoridad(tmp_path):
    """El router le dio otra IP: las tablets siguen confiando, nadie reinstala nada."""
    tls_local.asegurar(tmp_path, ips=["192.168.1.41"], nombres=["caja"])
    autoridad = (tmp_path / tls_local.CA).read_bytes()

    certificado, _ = tls_local.asegurar(tmp_path, ips=["192.168.1.77"], nombres=["caja"])

    assert "192.168.1.77" in _alternativos(certificado)[0]
    assert (tmp_path / tls_local.CA).read_bytes() == autoridad


def test_las_llaves_privadas_van_cifradas_con_la_llave_maestra(tmp_path):
    assert settings.MINAT_LLAVE_MAESTRA, "las pruebas corren con llave maestra"
    tls_local.asegurar(tmp_path, ips=["192.168.1.41"], nombres=["caja"])

    for nombre in (tls_local.CA_LLAVE, tls_local.SERVIDOR_LLAVE):
        contenido = (tmp_path / nombre).read_bytes()
        assert b"ENCRYPTED" in contenido
        with pytest.raises(TypeError):
            serialization.load_pem_private_key(contenido, password=None)


# --- las puertas -----------------------------------------------------------


def test_sin_pedirlo_solo_atiende_a_este_equipo(tmp_path):
    (unica,) = servidor.puertas(
        host="127.0.0.1", puerto=8000, red_local=False, puerto_red=8443, carpeta_tls=tmp_path
    )
    assert unica.host == "127.0.0.1"
    assert not unica.segura


def test_la_red_del_local_entra_solo_por_https(tmp_path):
    principal, red_local = servidor.puertas(
        host="127.0.0.1", puerto=8000, red_local=True, puerto_red=48443, carpeta_tls=tmp_path
    )
    assert (principal.host, principal.segura) == ("127.0.0.1", False)
    assert (red_local.host, red_local.segura) == ("0.0.0.0", True)
    assert red_local.direccion == "https://0.0.0.0:48443"
    assert red_local.certificado.is_file() and red_local.llave.is_file()


def test_las_direcciones_de_la_red_son_https():
    d = red.direcciones(8000, red_local=True, puerto_red=8443)
    if d["hay_red"]:
        assert d["la_red"] == f"https://{d['ip_red']}:8443"
    assert red.direcciones(8000, red_local=False)["la_red"] is None


@pytest.mark.parametrize(
    ("host", "esperado"),
    [
        ("127.0.0.1", True),
        ("127.5.5.5", True),
        ("::1", True),
        ("localhost", True),
        ("192.168.1.50", False),
        ("10.0.0.2", False),
        ("testclient", False),
        (None, False),
    ],
)
def test_que_cuenta_como_este_equipo(host, esperado):
    assert red.es_este_equipo(host) is esperado


# --- fuera de desarrollo, HTTP solo desde este equipo ----------------------


@pytest.fixture
def app_de_produccion(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "production")
    return create_app()


def test_http_desde_otro_equipo_se_rechaza(app_de_produccion):
    tablet = TestClient(app_de_produccion, client=("192.168.1.50", 50000))
    respuesta = tablet.get("/api/v1/health")
    assert respuesta.status_code == 403
    assert "HTTPS" in respuesta.json()["detail"]


def test_http_desde_este_equipo_pasa(app_de_produccion):
    ventana = TestClient(app_de_produccion, client=("127.0.0.1", 50000))
    assert ventana.get("/api/v1/health").status_code == 200


def test_https_desde_otro_equipo_pasa(app_de_produccion):
    tablet = TestClient(
        app_de_produccion, base_url="https://testserver", client=("192.168.1.50", 50000)
    )
    assert tablet.get("/api/v1/health").status_code == 200


def test_en_produccion_no_se_publica_el_mapa_de_la_api(app_de_produccion):
    ventana = TestClient(app_de_produccion, client=("127.0.0.1", 50000))
    assert ventana.get("/docs").status_code == 404
    assert ventana.get("/openapi.json").status_code == 404


def test_en_desarrollo_no_se_cierra_nada(monkeypatch):
    monkeypatch.setattr(settings, "APP_ENV", "development")
    tablet = TestClient(create_app(), client=("192.168.1.50", 50000))
    assert tablet.get("/api/v1/health").status_code == 200


# --- la cookie de sesión ---------------------------------------------------


def _peticion(esquema: str, cliente: str) -> Request:
    return Request(
        {
            "type": "http",
            "scheme": esquema,
            "client": (cliente, 50000),
            "server": ("minat", 8000),
            "path": "/",
            "headers": [],
            "query_string": b"",
        }
    )


@pytest.mark.parametrize(
    ("entorno", "proxy", "esquema", "cliente", "segura"),
    [
        ("development", False, "http", "192.168.1.50", False),
        ("production", False, "http", "127.0.0.1", False),  # la ventana de esta PC
        ("production", False, "https", "192.168.1.50", True),  # una tablet
        ("production", True, "http", "127.0.0.1", True),  # detrás de su proxy
        ("production", False, "http", "192.168.1.50", True),
    ],
)
def test_la_cookie_lleva_secure_salvo_en_esta_misma_pc(
    monkeypatch, entorno, proxy, esquema, cliente, segura
):
    from app.api.routes.sesion import cookie_segura

    monkeypatch.setattr(settings, "APP_ENV", entorno)
    monkeypatch.setattr(settings, "APP_PROXY", proxy)
    assert cookie_segura(_peticion(esquema, cliente)) is segura


# --- lo que reparte /red ---------------------------------------------------


def test_con_la_red_encendida_reparte_el_certificado_para_las_tablets(
    cliente_sin_llave, monkeypatch, tmp_path
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(settings, "MINAT_RED_LOCAL", True)
    tls_local.asegurar(ips=["192.168.1.41"], nombres=["caja"])

    enlaces = cliente_sin_llave.get("/api/v1/red").json()["enlaces"]
    respuesta = cliente_sin_llave.get("/api/v1/red/confianza.crt")

    assert enlaces["confianza"].endswith("/api/v1/red/confianza.crt")
    assert respuesta.status_code == 200
    assert respuesta.content.startswith(b"-----BEGIN CERTIFICATE-----")
    assert b"PRIVATE" not in respuesta.content


def test_con_la_red_apagada_no_hay_certificado_que_repartir(cliente_sin_llave, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_RED_LOCAL", False)
    assert cliente_sin_llave.get("/api/v1/red/confianza.crt").status_code == 404


# --- la app de escritorio --------------------------------------------------


def _escritorio():
    ruta = Path("despliegue/escritorio_app.py")
    especificacion = importlib.util.spec_from_file_location("escritorio_app", ruta)
    modulo = importlib.util.module_from_spec(especificacion)
    especificacion.loader.exec_module(modulo)
    return modulo


def _sin_app_env(monkeypatch):
    """_configurar_entorno escribe en os.environ: que el cambio no salga de la prueba.

    Con delenv a secas, si la variable no existía monkeypatch no anota nada
    que deshacer, y el APP_ENV=production que pone el escritorio quedaba
    para el resto de la suite (y para los procesos que lanza el ensayo).
    """
    for nombre in ("APP_ENV", "MINAT_RED_LOCAL"):
        monkeypatch.setenv(nombre, "provisorio")
        monkeypatch.delenv(nombre)


def test_el_escritorio_arranca_en_modo_produccion(tmp_path, monkeypatch):
    escritorio = _escritorio()
    _sin_app_env(monkeypatch)
    monkeypatch.setenv("MINAT_LLAVE_MAESTRA", "ya-hay-una")
    monkeypatch.setenv("MINAT_POS_RUTA", str(tmp_path))

    escritorio._configurar_entorno(tmp_path)

    assert "APP_ENV=production" in (tmp_path / ".env").read_text(encoding="utf-8")


def test_el_escritorio_respeta_un_modo_ya_elegido(tmp_path, monkeypatch):
    escritorio = _escritorio()
    _sin_app_env(monkeypatch)
    monkeypatch.setenv("MINAT_LLAVE_MAESTRA", "ya-hay-una")
    monkeypatch.setenv("MINAT_POS_RUTA", str(tmp_path))
    (tmp_path / ".env").write_text("APP_ENV=development\n", encoding="utf-8")

    escritorio._configurar_entorno(tmp_path)

    assert "APP_ENV=production" not in (tmp_path / ".env").read_text(encoding="utf-8")


def test_el_escritorio_ya_no_escucha_en_toda_la_red_por_http():
    texto = Path("despliegue/escritorio_app.py").read_text(encoding="utf-8")
    assert '"0.0.0.0"' not in texto


def test_con_el_sistema_del_local_la_red_se_abre_por_https(tmp_path, monkeypatch):
    """El POS del restaurante se usa desde tablets: al actualizar no se quedan afuera."""
    escritorio = _escritorio()
    _sin_app_env(monkeypatch)
    monkeypatch.setenv("MINAT_LLAVE_MAESTRA", "ya-hay-una")
    monkeypatch.setenv("MINAT_POS_RUTA", str(tmp_path))

    escritorio._configurar_entorno(tmp_path)

    assert "MINAT_RED_LOCAL=true" in (tmp_path / ".env").read_text(encoding="utf-8")


def test_si_alguien_decidio_cerrar_la_red_se_respeta(tmp_path, monkeypatch):
    escritorio = _escritorio()
    _sin_app_env(monkeypatch)
    monkeypatch.setenv("MINAT_LLAVE_MAESTRA", "ya-hay-una")
    monkeypatch.setenv("MINAT_POS_RUTA", str(tmp_path))
    (tmp_path / ".env").write_text("MINAT_RED_LOCAL=false\n", encoding="utf-8")

    escritorio._configurar_entorno(tmp_path)

    texto = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "MINAT_RED_LOCAL=false" in texto
    assert "MINAT_RED_LOCAL=true" not in texto


# --- el proxy: a quién se le cree (REAUD-03) --------------------------------


def test_uvicorn_le_cree_solo_al_proxy_declarado(monkeypatch):
    import run

    monkeypatch.setattr(settings, "APP_PROXY", True)
    monkeypatch.setattr(settings, "APP_PROXY_IPS", "10.0.0.5")
    assert run.opciones_de_uvicorn()["forwarded_allow_ips"] == "10.0.0.5"

    monkeypatch.setattr(settings, "APP_PROXY", False)
    assert run.opciones_de_uvicorn()["proxy_headers"] is False


def test_un_cliente_directo_no_puede_decir_que_viene_por_https(app_de_produccion, monkeypatch):
    """Con "*", cualquiera que llegara directo al servicio decía venir por HTTPS."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

    monkeypatch.setattr(settings, "APP_PROXY_IPS", "127.0.0.1")
    envuelta = ProxyHeadersMiddleware(app_de_produccion, trusted_hosts=settings.APP_PROXY_IPS)
    mentira = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "127.0.0.1"}

    directo = TestClient(envuelta, client=("203.0.113.9", 50000))
    assert directo.get("/api/v1/health", headers=mentira).status_code == 403

    proxy = TestClient(envuelta, client=("127.0.0.1", 50000))
    verdad = {"X-Forwarded-Proto": "https", "X-Forwarded-For": "203.0.113.9"}
    assert proxy.get("/api/v1/health", headers=verdad).status_code == 200


def test_revisar_produccion_marca_un_proxy_que_le_cree_a_cualquiera(monkeypatch):
    from scripts import revisar_produccion as rp

    monkeypatch.setattr(settings, "APP_PROXY", True)
    monkeypatch.setattr(settings, "APP_PROXY_IPS", "*")
    revision = rp.Revision()
    rp.revisar_exposicion(revision)
    assert ("GRAVE", "APP_PROXY_IPS") in {(e.strip(), t) for e, t, _ in revision.hallazgos}
