"""A qué SUNAT se le habla, y que producción no se active por accidente.

Antes, cualquier SUNAT_ENV distinto de "beta" era producción. Un "prueba" o
un "betta" mal escrito emitía comprobantes reales. Ahora hay tres ambientes
y producción pide un segundo candado puesto a propósito.
"""

import datetime

import httpx
import pytest
from sqlalchemy import select

from app.core.config import settings
from app.negocios.comprobantes import ComprobanteEmitido
from app.tributacion.sunat import simulado
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.cliente_soap import ClienteSunat, RespuestaSunat
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_panel import _certificar

ENVIAR = "/api/v1/tributacion/enviar"


@pytest.fixture(autouse=True)
def en_carpeta_propia(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def certificado(negocio, sesion, tmp_path):
    _certificar(negocio, sesion, tmp_path)


@pytest.fixture
def sin_red(monkeypatch):
    """Si algo intenta salir a internet, la prueba revienta."""

    def prohibido(*_a, **_k):
        raise AssertionError("se intentó salir a la red")

    monkeypatch.setattr(httpx, "post", prohibido)


def _a_donde_va(monkeypatch) -> list:
    """Captura a qué dirección y con qué usuario se mandó, sin red."""
    destinos = []

    def responde(self, nombre, datos):
        destinos.append((self.url, self.credenciales.username, self.credenciales.password))
        return RespuestaSunat(
            nombre_zip=f"R-{nombre}",
            contenido_zip=_zip(construir_cdr("0", "La Boleta ha sido aceptada")),
        )

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", responde)
    return destinos


def _zip(contenido: bytes) -> bytes:
    import io
    import zipfile

    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as paquete:
        paquete.writestr("R-doc.xml", contenido)
    return bufer.getvalue()


def _filas(sesion):
    return sesion.scalars(select(ComprobanteEmitido)).all()


# --- un ambiente que no existe no emite ------------------------------------


@pytest.mark.parametrize("ambiente", ["prueba", "prod", "betta", ""])
def test_un_ambiente_mal_escrito_no_emite_ni_gasta_numero(
    cliente_api, sesion, certificado, monkeypatch, ambiente
):
    monkeypatch.setattr(settings, "SUNAT_ENV", ambiente)
    destinos = _a_donde_va(monkeypatch)

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 503
    assert destinos == []
    assert _filas(sesion) == [], "no se gastó ningún número"


def test_mayusculas_y_espacios_no_cambian_el_ambiente(cliente_api, certificado, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", " Beta ")
    destinos = _a_donde_va(monkeypatch)

    assert cliente_api.post(ENVIAR, json=solicitud_boleta()).status_code == 200
    assert destinos[0][0] == settings.SUNAT_BETA_URL


# --- producción tiene dos candados -----------------------------------------


def test_produccion_sin_el_segundo_candado_no_emite(
    cliente_api, sesion, negocio, certificado, monkeypatch
):
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "SUNAT_ALLOW_PRODUCTION", False)
    negocio.sunat_usuario, negocio.sunat_password = "CHIFA01", "clave-sol"
    sesion.commit()
    destinos = _a_donde_va(monkeypatch)

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 503
    assert "SUNAT_ALLOW_PRODUCTION" in r.json()["detail"]
    assert destinos == []
    assert _filas(sesion) == []


def _produccion_lista(monkeypatch, negocio, sesion, tmp_path, *, respaldo: bool = True):
    """Todo lo que producción pide: los candados, la clave SOL, licencia y respaldo."""
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "SUNAT_ALLOW_PRODUCTION", True)
    monkeypatch.setattr(settings, "SUNAT_PRODUCCION_URL", "https://sunat.example/billService")
    monkeypatch.setattr(
        settings, "MINAT_RESPALDO_RUTA", str(tmp_path / "respaldo") if respaldo else ""
    )
    negocio.sunat_usuario, negocio.sunat_password = "CHIFA01", "clave-sol"
    negocio.licencia_hasta = datetime.date.today() + datetime.timedelta(days=30)
    sesion.commit()


def test_produccion_con_los_dos_candados_usa_la_clave_sol_y_su_direccion(
    cliente_api, sesion, negocio, certificado, monkeypatch, tmp_path
):
    _produccion_lista(monkeypatch, negocio, sesion, tmp_path)
    destinos = _a_donde_va(monkeypatch)

    assert cliente_api.post(ENVIAR, json=solicitud_boleta()).status_code == 200
    assert destinos == [("https://sunat.example/billService", f"{negocio.ruc}CHIFA01", "clave-sol")]


def test_produccion_sin_respaldo_no_gasta_un_numero(
    cliente_api, sesion, negocio, certificado, monkeypatch, tmp_path
):
    """MIN-02: antes MINAT avisaba y seguía emitiendo sin respaldo."""
    _produccion_lista(monkeypatch, negocio, sesion, tmp_path, respaldo=False)
    destinos = _a_donde_va(monkeypatch)

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 503
    assert "MINAT_RESPALDO_RUTA" in r.json()["detail"]
    assert destinos == []
    assert _filas(sesion) == [], "no se gastó ningún número"


# --- beta: la dirección y el usuario salen de la configuración -------------


def test_beta_usa_su_direccion_y_el_usuario_publico(cliente_api, negocio, certificado, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "beta")
    monkeypatch.setattr(settings, "SUNAT_BETA_URL", "https://beta.example/billService?wsdl")
    destinos = _a_donde_va(monkeypatch)

    assert cliente_api.post(ENVIAR, json=solicitud_boleta()).status_code == 200
    url, usuario, clave = destinos[0]
    assert url == "https://beta.example/billService", "el ?wsdl se quita"
    assert usuario == f"{negocio.ruc}MODDATOS"
    assert clave == "MODDATOS"


# --- simulado: todo funciona y nada sale a la red --------------------------


def test_simulado_emite_sin_red_y_lo_dice(cliente_api, sesion, certificado, sin_red, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "simulado")

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 200, r.text
    assert r.json()["ambiente"] == "simulado"
    assert r.json()["descripcion"] == simulado.DESCRIPCION
    (fila,) = _filas(sesion)
    assert fila.estado == "aceptado"
    assert "SIMULADO" in fila.descripcion_sunat


def test_simulado_cierra_el_resumen_diario(cliente_api, sesion, certificado, sin_red, monkeypatch):
    monkeypatch.setattr(settings, "SUNAT_ENV", "simulado")
    cliente_api.post(ENVIAR, json=solicitud_boleta())
    # El resumen es para lo que no llegó solo (AUD-03): esta boleta no llegó.
    (fila,) = _filas(sesion)
    fila.estado, fila.codigo_sunat = EstadoComprobante.PENDIENTE.value, None
    sesion.commit()

    enviado = cliente_api.post("/api/v1/tributacion/resumen/dia")
    assert enviado.status_code == 200, enviado.text
    ticket = enviado.json()["ticket"]
    assert ticket.startswith("SIM-")

    cerrado = cliente_api.get(f"/api/v1/tributacion/ticket/{ticket}")

    assert cerrado.json()["aceptado"] is True
    (fila,) = _filas(sesion)
    sesion.refresh(fila)
    assert fila.resumen_diario, "la boleta quedó informada en el resumen simulado"
    assert fila.estado == EstadoComprobante.ACEPTADO.value, "y deja de estar pendiente"


def test_produccion_sin_llave_maestra_no_emite(cliente_api, sesion, negocio, tmp_path, monkeypatch):
    """La clave SOL real de un contribuyente no se guarda en claro.

    La llave se vacía ANTES de cargar los secretos, como en una instalación
    que nunca la tuvo: ahí quedan en claro, y producción no debe arrancar.
    """
    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", "")
    _certificar(negocio, sesion, tmp_path)
    monkeypatch.setattr(settings, "SUNAT_ENV", "produccion")
    monkeypatch.setattr(settings, "SUNAT_ALLOW_PRODUCTION", True)
    negocio.sunat_usuario, negocio.sunat_password = "CHIFA01", "clave-sol"
    sesion.commit()
    destinos = _a_donde_va(monkeypatch)

    r = cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert r.status_code == 503
    assert "MINAT_LLAVE_MAESTRA" in r.json()["detail"]
    assert destinos == []
