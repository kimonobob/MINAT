"""Cada boleta llega a SUNAT por un solo camino (auditoría, AUD-03).

La norma pide el resumen diario "salvo que opte por enviar, en lugar de ese
resumen, un ejemplar de la boleta" (RS 114-2019, num. 7.3 de la RS
097-2012). MINAT manda cada boleta sola; el resumen es para las que no
llegaron. Antes iban por los dos lados, y una boleta informada por un
resumen aceptado seguía pendiente: el reintento la mandaba otra vez sola y,
si SUNAT rechazaba ese reenvío, quedaba "rechazada" estando informada.
"""

from sqlalchemy import select

from app.negocios.comprobantes import ComprobanteEmitido
from app.tributacion.sunat.cdr import EstadoComprobante
from tests.conftest import solicitud_boleta
from tests.test_ciclo_resumen import TICKET, _sunat_recibe_el_resumen, _sunat_responde_el_ticket
from tests.test_panel import _certificar
from tests.test_reintento_pendientes import (  # noqa: F401 - fixtures autouse
    BASE,
    REINTENTAR,
    _pendientes,
    _sunat_contesta,
    _sunat_falla,
    en_carpeta_propia,
    sin_margen_en_vuelo,
)

RESUMEN_DEL_DIA = f"{BASE}/tributacion/resumen/dia"


def test_una_boleta_aceptada_sola_no_entra_al_resumen(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_contesta(monkeypatch)
    assert (
        cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta()).status_code == 200
    )

    _sunat_recibe_el_resumen(monkeypatch)
    cuerpo = cliente_api.post(RESUMEN_DEL_DIA).json()

    assert cuerpo["informadas"] == 0


def test_la_pendiente_informada_por_resumen_queda_aceptada_y_no_se_reenvia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_recibe_el_resumen(monkeypatch)
    identificador = cliente_api.post(RESUMEN_DEL_DIA).json()["resumen"]
    _sunat_responde_el_ticket(monkeypatch, "0", identificador)
    assert cliente_api.get(f"{BASE}/tributacion/ticket/{TICKET}").json()["aceptado"] is True

    envios = _sunat_falla(monkeypatch, "2999", "no debería llegar a mandarse")
    cliente_api.post(REINTENTAR)

    sesion.refresh(fila)
    assert envios == [], "ya está informada: no se manda sola"
    assert fila.estado == EstadoComprobante.ACEPTADO.value
    assert fila.resumen_diario == identificador


def test_mientras_el_resumen_espera_su_ticket_tampoco_se_manda_sola(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    (fila,) = _pendientes(cliente_api, negocio, sesion, tmp_path, monkeypatch)
    _sunat_recibe_el_resumen(monkeypatch)
    cliente_api.post(RESUMEN_DEL_DIA)

    envios = _sunat_contesta(monkeypatch)
    cliente_api.post(REINTENTAR)

    sesion.refresh(fila)
    assert envios == []
    assert fila.estado == EstadoComprobante.PENDIENTE.value
    assert sesion.scalars(select(ComprobanteEmitido)).one().resumen_ticket == TICKET
