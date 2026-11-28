"""Boleta de más de S/ 700: va con el documento del cliente (RS 303-2018/SUNAT).

La norma: tipo y número de documento del adquirente "cuando el importe total
por boleta de venta electrónica supere la suma de setecientos soles". El
tope es el total con IGV, y "supere" deja afuera los S/ 700.00 justos.
"""

import pytest

from app.tributacion.domain.enums import TipoComprobante, TipoDocumentoIdentidad
from app.tributacion.services.tax_calculator import TaxCalculator
from tests.conftest import construir_cliente, construir_item

GENERICO = construir_cliente(TipoDocumentoIdentidad.NO_DOMICILIADO_SIN_RUC, "00000000")


def _boleta(comprobante_factory, cliente, total):
    return comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente, [construir_item(precio_unitario=total)]
    )


def test_sin_documento_y_sobre_700_no_se_emite(comprobante_factory):
    with pytest.raises(ValueError, match="DNI"):
        TaxCalculator().calcular(_boleta(comprobante_factory, GENERICO, "700.01"))


def test_justo_700_todavia_va_sin_documento(comprobante_factory):
    calculado = TaxCalculator().calcular(_boleta(comprobante_factory, GENERICO, "700.00"))
    assert str(calculado.totales.importe_total) == "700.00"


def test_con_dni_no_hay_tope(comprobante_factory):
    TaxCalculator().calcular(_boleta(comprobante_factory, construir_cliente(), "1500.00"))


def test_por_la_api_se_explica_y_no_gasta_numero(cliente_api, negocio, sesion, tmp_path):
    from app.negocios.servicio import ultimo_correlativo
    from tests.conftest import solicitud_boleta
    from tests.test_panel import _certificar

    _certificar(negocio, sesion, tmp_path)
    cuerpo = solicitud_boleta()
    cuerpo["cliente"] = {
        "tipo_documento": "0",
        "numero_documento": "00000000",
        "nombre_razon_social": "CLIENTES VARIOS",
    }
    cuerpo["items"][0]["precio_unitario"] = "800.00"

    r = cliente_api.post("/api/v1/tributacion/enviar", json=cuerpo)

    assert r.status_code == 422
    assert "DNI" in r.text
    assert ultimo_correlativo(sesion, negocio, TipoComprobante.BOLETA, "B001") == 0
