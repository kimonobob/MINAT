import pytest
from pydantic import ValidationError

from app.tributacion.domain.comprobante import Comprobante
from app.tributacion.domain.enums import TipoComprobante, TipoDocumentoIdentidad
from app.tributacion.services.document_validator import DocumentValidator
from tests.conftest import DNI_FICTICIO, RUC_FICTICIO, construir_cliente, construir_item


def test_factura_con_serie_boleta_falla(comprobante_factory, cliente_ruc):
    with pytest.raises(ValidationError):
        comprobante_factory(TipoComprobante.FACTURA, "B001", cliente_ruc, [construir_item()])


def test_boleta_con_serie_factura_falla(comprobante_factory, cliente_dni):
    with pytest.raises(ValidationError):
        comprobante_factory(TipoComprobante.BOLETA, "F001", cliente_dni, [construir_item()])


def test_serie_mal_formada_falla(comprobante_factory, cliente_dni):
    with pytest.raises(ValidationError):
        comprobante_factory(TipoComprobante.BOLETA, "B01", cliente_dni, [construir_item()])


def test_correlativo_cero_falla(empresa, establecimiento, cliente_dni):
    with pytest.raises(ValidationError):
        Comprobante(
            tipo=TipoComprobante.BOLETA,
            serie="B001",
            numero=0,
            emisor=empresa,
            establecimiento=establecimiento,
            cliente=cliente_dni,
            items=[construir_item()],
        )


def test_factura_a_cliente_dni_falla(comprobante_factory):
    with pytest.raises(ValidationError):
        comprobante_factory(
            TipoComprobante.FACTURA,
            "F001",
            construir_cliente(TipoDocumentoIdentidad.DNI, DNI_FICTICIO),
            [construir_item()],
        )


def test_factura_a_cliente_ruc_pasa(comprobante_factory, cliente_ruc):
    comprobante = comprobante_factory(
        TipoComprobante.FACTURA, "F001", cliente_ruc, [construir_item()]
    )
    assert comprobante.serie == "F001"


def test_boleta_admite_cliente_generico(comprobante_factory):
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA,
        "B001",
        construir_cliente(TipoDocumentoIdentidad.NO_DOMICILIADO_SIN_RUC, "-"),
        [construir_item()],
    )
    assert comprobante.cliente.tipo_documento == TipoDocumentoIdentidad.NO_DOMICILIADO_SIN_RUC


def test_document_validator_aprueba_comprobante_valido(comprobante_factory, cliente_dni):
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
    )
    DocumentValidator().validar(comprobante)


def test_correlativo_supera_ocho_digitos_falla(empresa, establecimiento, cliente_dni):
    """SUNAT admite un correlativo de hasta 8 dígitos por serie."""
    with pytest.raises(ValidationError):
        Comprobante(
            tipo=TipoComprobante.BOLETA,
            serie="B001",
            numero=100_000_000,
            emisor=empresa,
            establecimiento=establecimiento,
            cliente=cliente_dni,
            items=[construir_item()],
        )


def test_correlativo_maximo_de_ocho_digitos_es_valido(
    empresa, establecimiento, cliente_dni
):
    comprobante = Comprobante(
        tipo=TipoComprobante.BOLETA,
        serie="B001",
        numero=99_999_999,
        emisor=empresa,
        establecimiento=establecimiento,
        cliente=cliente_dni,
        items=[construir_item()],
    )
    assert comprobante.numero == 99_999_999
