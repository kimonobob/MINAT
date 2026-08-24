from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.empresa import EmpresaEmisora
from app.tributacion.domain.enums import TipoDocumentoIdentidad, UnidadMedida
from app.tributacion.domain.producto import Producto
from tests.conftest import construir_empresa, construir_item


def test_cantidad_cero_falla():
    with pytest.raises(ValidationError):
        construir_item(cantidad="0")


def test_cantidad_negativa_falla():
    with pytest.raises(ValidationError):
        construir_item(cantidad="-1")


def test_descuento_superior_al_importe_falla():
    with pytest.raises(ValidationError):
        construir_item(precio_unitario="118.00", descuento="200.00")


def test_dni_longitud_incorrecta_falla():
    with pytest.raises(ValidationError):
        Cliente(
            tipo_documento=TipoDocumentoIdentidad.DNI,
            numero_documento="1234567",
            nombre_razon_social="Cliente Corto",
        )


def test_ruc_longitud_incorrecta_falla():
    with pytest.raises(ValidationError):
        Cliente(
            tipo_documento=TipoDocumentoIdentidad.RUC,
            numero_documento="2012345678",
            nombre_razon_social="Cliente RUC Malo",
        )


def test_ruc_con_letras_falla():
    with pytest.raises(ValidationError):
        EmpresaEmisora(
            ruc="2012345678A",
            razon_social="Empresa Test SAC",
            direccion="Av. Siempre Viva 742",
            ubigeo="150101",
            departamento="LIMA",
            provincia="LIMA",
            distrito="SAN ISIDRO",
        )


def test_ubigeo_invalido_falla():
    datos = construir_empresa().model_dump()
    datos["ubigeo"] = "15010"
    with pytest.raises(ValidationError):
        EmpresaEmisora(**datos)


def test_producto_sin_codigo_sunat_se_crea_igual():
    producto = Producto(
        codigo="P001",
        descripcion="Inca Kola 500ml",
        unidad_medida=UnidadMedida.NIU,
        precio_unitario=Decimal("5.00"),
        afectacion_igv="10",
    )
    assert producto.codigo_sunat is None
    assert producto.precio_unitario == Decimal("5.00")
