"""Cobrar en dólares: qué exige MINAT antes de dejar emitir.

Dos reglas, y las dos existen porque el error que evitan es silencioso:

1. **Una factura en dólares lleva el tipo de cambio del día.** Sin él el
   comprobante dice cuánto se cobró pero no cuánto se tributó, y ese es
   justamente el dato con el que SUNAT convierte a soles.

2. **Una boleta no se emite en dólares.** Se emitiría sin problema y
   después no se podría informar: el resumen diario va en soles. El local
   se quedaría con boletas entregadas al cliente que no puede declarar, y
   sin manera de arreglarlo. Para cobrar en dólares está la factura, que se
   envía una por una.
"""

import datetime
from decimal import Decimal

import pytest

from app.tributacion import cambio
from tests.conftest import solicitud_boleta

BASE = "/api/v1/tributacion"


def solicitud_factura(**cambios) -> dict:
    cuerpo = solicitud_boleta()
    cuerpo.update(
        tipo="01",
        serie="F001",
        cliente={
            "tipo_documento": "6",
            "numero_documento": "20601030013",
            "nombre_razon_social": "IMPORTACIONES DEL SUR SAC",
        },
    )
    cuerpo.update(cambios)
    return cuerpo


@pytest.fixture
def con_tipo_de_cambio(sesion):
    """El del día ya consultado y guardado, como estaría en un local real."""
    cambio.registrar_a_mano(sesion, datetime.date.today(), Decimal("3.756"))


# --- lo que sí se emite ----------------------------------------------------


def test_una_factura_en_dolares_lleva_el_tipo_de_cambio(cliente_api, con_tipo_de_cambio):
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_factura(moneda="USD"))

    assert respuesta.status_code == 200
    assert respuesta.json()["comprobante"]["tipo_cambio"] == "3.756"


def test_la_caja_puede_mandar_el_suyo(cliente_api, sesion):
    """Para el día que el servicio esté caído y el local no pueda parar."""
    respuesta = cliente_api.post(
        f"{BASE}/calcular", json=solicitud_factura(moneda="USD", tipo_cambio="3.812")
    )

    assert respuesta.status_code == 200
    assert respuesta.json()["comprobante"]["tipo_cambio"] == "3.812"
    # Y queda guardado: la siguiente factura del mismo día usa el mismo, en
    # vez de que dos facturas de la misma tarde conviertan a distinto.
    assert cambio.consultar(sesion, datetime.date.today()).venta == Decimal("3.812")


def test_el_xml_en_dolares_declara_la_conversion(cliente_api, con_tipo_de_cambio):
    respuesta = cliente_api.post(f"{BASE}/xml", json=solicitud_factura(moneda="USD"))

    assert respuesta.status_code == 200
    xml = respuesta.text
    assert "<cbc:CalculationRate>3.756</cbc:CalculationRate>" in xml
    assert "<cbc:TargetCurrencyCode>PEN</cbc:TargetCurrencyCode>" in xml


# --- lo que no ------------------------------------------------------------


def test_sin_tipo_de_cambio_no_se_emite(cliente_api):
    """No hay proveedor configurado en las pruebas: tiene que decirlo, no inventar."""
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_factura(moneda="USD"))

    assert respuesta.status_code == 422
    assert "tipo_cambio" in respuesta.json()["detail"]


def test_una_venta_en_soles_no_admite_tipo_de_cambio(cliente_api):
    """Mandarlo significa que quien armó la venta creyó estar en otra moneda."""
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta(tipo_cambio="3.756"))

    assert respuesta.status_code == 422
    assert "no lleva tipo de cambio" in respuesta.json()["detail"]


def test_una_boleta_en_dolares_no_se_emite(cliente_api, con_tipo_de_cambio):
    """Se emitiría bien y después no se podría informar en el resumen."""
    respuesta = cliente_api.post(f"{BASE}/calcular", json=solicitud_boleta(moneda="USD"))

    assert respuesta.status_code == 422
    assert "emite factura" in respuesta.json()["detail"]


def test_una_factura_en_dolares_no_gasta_numero_si_falta_el_dato(cliente_api):
    """La comprobación va antes de reservar el correlativo, como las demás."""
    cliente_api.post(f"{BASE}/emitir", json=solicitud_factura(moneda="USD"))

    siguiente = cliente_api.post(f"{BASE}/calcular", json=solicitud_factura())
    assert siguiente.json()["comprobante"]["numero"] == 1
