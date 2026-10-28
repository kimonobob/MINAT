"""A dónde va el actualizador, y a dónde no (REAUD-04).

La firma cuida lo que se instala: de cualquier dirección solo puede venir un
paquete de MINAT, o ninguno. Lo que no cuidaba era a dónde iba el servidor a
preguntar: quien administra un negocio escribe la fuente, y el servidor iba
a donde le dijeran, incluidas sus direcciones internas, y seguía cualquier
redirección.
"""

import socket

import httpx
import pytest

from app.core import actualizacion
from app.core.config import settings
from tests.test_maestro import admin  # noqa: F401 - fixture

BASE_M = "/api/v1/maestro"


@pytest.fixture
def en_beta(monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_RED_PRIVADA", None)


@pytest.fixture
def en_produccion(monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_RED_PRIVADA", None)


@pytest.mark.parametrize(
    ("url", "motivo"),
    [
        ("http://169.254.169.254/latest/meta-data", "interna"),
        ("https://127.0.0.1:9000", "este mismo equipo"),
        ("http://[::1]:9000", "este mismo equipo"),
        ("http://0.0.0.0:9000", "interna"),
        ("http://224.0.0.1", "interna"),
        ("ftp://8.8.8.8/x", "http o https"),
        ("https://usuario:clave@8.8.8.8/x", "usuario ni contraseña"),
        ("http://8.8.8.8/x", "solo por https"),
    ],
)
def test_lo_que_nunca_se_visita(en_beta, url, motivo):
    assert motivo in actualizacion.motivo_para_no_ir(url)


def test_internet_por_https_si(en_produccion):
    assert actualizacion.motivo_para_no_ir("https://8.8.8.8/minat") is None


@pytest.mark.parametrize(
    "url", ["http://192.168.1.36:9000", "http://10.0.0.5", "http://100.80.1.2:9000"]
)
def test_en_beta_se_prueba_desde_la_red_del_local_o_tailscale(en_beta, url):
    assert actualizacion.motivo_para_no_ir(url) is None


@pytest.mark.parametrize(
    "url", ["http://192.168.1.36:9000", "https://10.0.0.5", "http://100.80.1.2"]
)
def test_en_produccion_no_se_actualiza_desde_una_red_privada(en_produccion, url):
    assert "red privada" in actualizacion.motivo_para_no_ir(url)


def test_produccion_puede_permitir_la_red_privada_desde_el_env(en_produccion, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_RED_PRIVADA", True)
    assert actualizacion.motivo_para_no_ir("http://192.168.1.36:9000") is None


def test_se_mira_a_donde_resuelve_el_nombre(en_produccion, monkeypatch):
    """Un nombre de afuera que apunta adentro es adentro."""

    def resuelve_adentro(host, puerto, *a, **k):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", puerto))]

    monkeypatch.setattr(socket, "getaddrinfo", resuelve_adentro)
    assert "interna" in actualizacion.motivo_para_no_ir("https://actualizaciones.example.com")


def test_una_redireccion_hacia_adentro_se_corta(en_produccion):
    """Lo que antes pasaba: el servidor seguía la redirección adonde fuera."""
    visitadas = []

    def servidor(peticion: httpx.Request) -> httpx.Response:
        visitadas.append(str(peticion.url))
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data"})

    with (
        actualizacion.cliente(5, httpx.MockTransport(servidor)) as http,
        pytest.raises(actualizacion.DestinoNoPermitido),
    ):
        http.get("https://8.8.8.8/manifiesto.json")

    assert visitadas == ["https://8.8.8.8/manifiesto.json"], "nunca llegó a la interna"


def test_revisar_no_va_a_una_fuente_interna_del_env(en_produccion, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_URL", "http://169.254.169.254")
    with pytest.raises(actualizacion.DestinoNoPermitido):
        actualizacion.revisar()


# --- desde la consola --------------------------------------------------------


def test_la_consola_no_acepta_una_fuente_interna(admin, sesion, monkeypatch):  # noqa: F811
    from app.core import entorno

    guardado = {}
    monkeypatch.setattr(entorno, "guardar", lambda v, **k: guardado.update(v))

    r = admin.put(f"{BASE_M}/actualizacion/fuente", json={"origen": "http://169.254.169.254"})

    assert r.status_code == 400
    assert "interna" in r.json()["detail"]
    assert guardado == {}


def test_en_produccion_la_consola_no_acepta_la_red_del_local(admin, sesion, monkeypatch):  # noqa: F811
    from app.core import entorno

    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "MINAT_ACTUALIZACION_RED_PRIVADA", None)
    monkeypatch.setattr(entorno, "guardar", lambda v, **k: None)

    r = admin.put(f"{BASE_M}/actualizacion/fuente", json={"origen": "http://192.168.1.36:9000"})

    assert r.status_code == 400
    assert "GitHub" in r.json()["detail"]


# --- volver atrás --------------------------------------------------------------


def test_al_cambiar_el_motor_la_version_anterior_queda_al_lado(tmp_path, monkeypatch):
    """Sin la versión anterior no hay plan de reversión: el .bat la guarda antes de cambiar."""
    monkeypatch.setattr(actualizacion, "_bajar_verificado", lambda url, sha: b"motor nuevo")
    act = actualizacion.Actualizacion(
        version="1.0.0",
        notas="",
        hay_interfaz=False,
        hay_motor=True,
        url_interfaz=None,
        sha_interfaz=None,
        url_motor="https://8.8.8.8/MINAT.exe",
        sha_motor="x",
    )
    exe = tmp_path / "MINAT.exe"
    exe.write_bytes(b"motor actual")

    bat = actualizacion.preparar_motor(act, exe).read_text(encoding="utf-8")

    guardar = bat.index('copy /Y "MINAT.exe" "MINAT-anterior.exe"')
    cambiar = bat.index('move /Y "MINAT-nuevo.exe" "MINAT.exe"')
    assert guardar < cambiar, "primero se guarda la que estaba"
    assert (tmp_path / "MINAT-nuevo.exe").read_bytes() == b"motor nuevo"
