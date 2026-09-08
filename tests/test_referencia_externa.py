"""Reintentar no puede costarle dos boletas al cliente.

Esto existe por el POS del local. La caja del chifa pide emitir, se corta
el wifi justo ahí y la cajera —que no vio ninguna respuesta— vuelve a darle
a cobrar. Sin una referencia que ate las dos peticiones a la misma venta,
salen dos comprobantes de la misma comida y los dos quedan informados.

La referencia es del sistema que origina la venta: su número de cuenta.
MINAT no la interpreta, solo se niega a emitir dos veces con la misma.
"""

from decimal import Decimal

import pytest

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.servicio import ultimo_correlativo
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio
from tests.conftest import solicitud_boleta
from tests.test_panel import _certificar, _sunat_responde

BASE = "/api/v1"

REFERENCIA = "V-mesa7-1787605184"


def cuenta_del_local(**cambios) -> dict:
    """Lo que manda la caja del chifa: la venta, con su nombre de allá."""
    return solicitud_boleta(referencia_externa=REFERENCIA, **cambios)


def _emitidos(sesion, negocio) -> list[ComprobanteEmitido]:
    return (
        sesion.query(ComprobanteEmitido).filter(ComprobanteEmitido.negocio_id == negocio.id).all()
    )


# --- el reintento ----------------------------------------------------------


def test_dos_envios_de_la_misma_venta_dan_un_solo_comprobante(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """El caso que motiva todo: la cajera aprieta cobrar dos veces."""
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    primera = cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    segunda = cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())

    assert primera.status_code == 200
    assert segunda.status_code == 200
    assert primera.json()["comprobante"] == segunda.json()["comprobante"]
    assert "repetida" not in primera.json()
    assert segunda.json()["repetida"] is True
    assert len(_emitidos(sesion, negocio)) == 1


def test_el_reintento_no_gasta_otro_correlativo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Un hueco en la numeración se explica; una boleta de más, no."""
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    despues_de_la_primera = ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001")

    cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    assert ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == (
        despues_de_la_primera
    )


def test_ventas_distintas_emiten_por_separado(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    """La protección es por venta, no un candado sobre la caja entera."""
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    otra = cliente_api.post(
        f"{BASE}/tributacion/enviar", json=solicitud_boleta(referencia_externa="V-mesa8-999")
    )

    assert otra.status_code == 200
    assert len(_emitidos(sesion, negocio)) == 2


def test_sin_referencia_cada_envio_es_una_venta_nueva(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Quien no manda referencia —un curl a mano— no queda limitado a uno."""
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))

    cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta())
    cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta())

    assert len(_emitidos(sesion, negocio)) == 2


# --- el caso feo: se emitió pero SUNAT no contestó -------------------------


def test_una_venta_que_quedo_pendiente_no_se_vuelve_a_emitir(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Lo peor que puede pasar: el número se gastó y nadie sabe si llegó.

    El comprobante existe, consumió su correlativo y quedó pendiente de
    informar. Reintentar desde la caja tiene que devolver ese mismo, no
    emitir uno nuevo encima.
    """
    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)

    primera = cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    assert primera.status_code == 502

    segunda = cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    assert segunda.status_code == 200
    assert segunda.json()["repetida"] is True
    assert segunda.json()["estado"] == "pendiente"
    assert len(_emitidos(sesion, negocio)) == 1


def test_una_venta_rechazada_si_se_puede_corregir_y_reemitir(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    """Un rechazo no quema la referencia: hay que poder corregir y reenviar.

    Si el rechazo dejara la referencia tomada, la única salida sería
    inventarle otro nombre a la misma venta desde el local.
    """
    from app.tributacion.sunat.cliente_soap import RechazoSunat
    from tests.test_cdr import construir_cdr

    _certificar(negocio, sesion, tmp_path)

    def rechaza(self, nombre, datos):
        raise RechazoSunat("2335", "El dato ingresado no cumple con el formato")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", rechaza)
    rechazada = cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    assert rechazada.status_code == 422

    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    corregida = cliente_api.post(f"{BASE}/tributacion/enviar", json=cuenta_del_local())
    assert corregida.status_code == 200
    assert "repetida" not in corregida.json()


# --- lo que la referencia no es --------------------------------------------


@pytest.mark.parametrize("larga", ["x" * 61])
def test_una_referencia_desmedida_se_rechaza(cliente_api, larga):
    respuesta = cliente_api.post(
        f"{BASE}/tributacion/calcular", json=solicitud_boleta(referencia_externa=larga)
    )
    assert respuesta.status_code == 422


def test_la_referencia_no_toca_los_importes(cliente_api):
    """Es metadato del emisor: no entra en el cálculo ni en el XML."""
    con = cliente_api.post(f"{BASE}/tributacion/calcular", json=cuenta_del_local()).json()
    sin = cliente_api.post(f"{BASE}/tributacion/calcular", json=solicitud_boleta()).json()
    assert Decimal(con["totales"]["importe_total"]) == Decimal(sin["totales"]["importe_total"])
