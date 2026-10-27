"""Cada comprobante deja rastro de cómo llegó a su estado.

La pregunta llega meses después: "¿por qué esta boleta se informó tarde?".
El estado actual no la responde; el historial sí.
"""

from datetime import timedelta

import pytest

from app.negocios.comprobantes import historial_de
from app.tributacion import reintento
from app.tributacion.sunat.cliente_soap import ClienteSunat, RechazoSunat
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_maestro import admin  # noqa: F401 - fixture
from tests.test_panel import _certificar, _sunat_responde

ENVIAR = "/api/v1/tributacion/enviar"


@pytest.fixture(autouse=True)
def en_carpeta_propia(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


def _estados(historial):
    return [(e["estado_anterior"], e["estado"], e["codigo_sunat"]) for e in historial]


def _unica(sesion):
    from app.negocios.comprobantes import ComprobanteEmitido

    (fila,) = sesion.query(ComprobanteEmitido).all()
    return fila


def test_una_boleta_aceptada_pasa_por_pendiente(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Nace pendiente (se registra antes de enviar) y la constancia la acepta."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert _estados(historial_de(sesion, _unica(sesion))) == [
        (None, "pendiente", None),
        ("pendiente", "aceptado", "0"),
    ]


def test_un_pendiente_que_llega_despues_cuenta_toda_su_historia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)

    def sunat_no_puede(self, nombre, datos):
        raise RechazoSunat(codigo="0109", mensaje="El sistema no puede responder")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", sunat_no_puede)
    cliente_api.post(ENVIAR, json=solicitud_boleta())

    monkeypatch.setattr(reintento, "margen_en_vuelo", lambda: timedelta(0))
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post("/api/v1/tributacion/pendientes/reintentar")

    historial = historial_de(sesion, _unica(sesion))
    assert _estados(historial) == [
        (None, "pendiente", None),
        ("pendiente", "pendiente", "0109"),
        ("pendiente", "aceptado", "0"),
    ]
    assert historial[1]["detalle"] == "El sistema no puede responder"


def test_el_detalle_del_panel_trae_el_historial(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post(ENVIAR, json=solicitud_boleta())

    r = cliente_api.get("/api/v1/panel/comprobantes/B001-1")

    assert r.status_code == 200
    assert [e["estado"] for e in r.json()["historial"]] == ["pendiente", "aceptado"]


def test_la_consola_ve_el_historial(
    cliente_api,
    admin,  # noqa: F811
    negocio,
    sesion,
    tmp_path,
    monkeypatch,
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post(ENVIAR, json=solicitud_boleta())

    r = admin.get(f"/api/v1/maestro/negocios/{negocio.ruc}/historial/B001-1")

    assert r.status_code == 200
    assert r.json()["comprobante"] == "B001-00000001"
    assert len(r.json()["historial"]) == 2


def test_un_cambio_que_no_toca_el_estado_no_ensucia_el_historial(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Anotar el resumen en una boleta no es un cambio de estado."""
    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post(ENVIAR, json=solicitud_boleta())
    fila = _unica(sesion)

    fila.resumen_ticket = "1787000000001"
    sesion.commit()

    assert len(historial_de(sesion, fila)) == 2
