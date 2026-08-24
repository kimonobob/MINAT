from decimal import Decimal

import pytest

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.comprobante import Comprobante
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.enums import (
    Moneda,
    TipoAfectacionIGV,
    TipoComprobante,
    TipoDocumentoIdentidad,
    UnidadMedida,
)
from app.tributacion.domain.item import ComprobanteItem

RUC_FICTICIO = "20123456789"
DNI_FICTICIO = "12345678"


def construir_empresa() -> EmpresaEmisora:
    return EmpresaEmisora(
        ruc=RUC_FICTICIO,
        razon_social="Restaurant El Sabor SAC",
        nombre_comercial="El Sabor",
        direccion="Av. Los Proceres 123",
        ubigeo="150101",
        departamento="LIMA",
        provincia="LIMA",
        distrito="SAN ISIDRO",
    )


def construir_establecimiento() -> Establecimiento:
    return Establecimiento(
        codigo="0001",
        nombre="Local Principal",
        direccion="Av. Los Proceres 123",
        ubigeo="150101",
        departamento="LIMA",
        provincia="LIMA",
        distrito="SAN ISIDRO",
    )


def construir_cliente(
    tipo: TipoDocumentoIdentidad = TipoDocumentoIdentidad.DNI,
    numero: str = DNI_FICTICIO,
) -> Cliente:
    return Cliente(
        tipo_documento=tipo,
        numero_documento=numero,
        nombre_razon_social="Cliente de Prueba",
    )


def construir_item(
    codigo: str = "P001",
    descripcion: str = "Lomo Saltado",
    unidad_medida: UnidadMedida = UnidadMedida.NIU,
    cantidad: str | Decimal = "1",
    precio_unitario: str = "118.00",
    afectacion_igv: TipoAfectacionIGV = TipoAfectacionIGV.GRAVADO,
    tasa_igv: str = "18.00",
    descuento: str = "0.00",
) -> ComprobanteItem:
    return ComprobanteItem(
        codigo=codigo,
        descripcion=descripcion,
        unidad_medida=unidad_medida,
        cantidad=Decimal(str(cantidad)),
        precio_unitario=Decimal(precio_unitario),
        afectacion_igv=afectacion_igv,
        tasa_igv=Decimal(tasa_igv),
        descuento=Decimal(descuento),
    )


@pytest.fixture
def empresa() -> EmpresaEmisora:
    return construir_empresa()


@pytest.fixture
def establecimiento() -> Establecimiento:
    return construir_establecimiento()


@pytest.fixture
def cliente_dni() -> Cliente:
    return construir_cliente()


@pytest.fixture
def cliente_ruc() -> Cliente:
    return construir_cliente(TipoDocumentoIdentidad.RUC, RUC_FICTICIO)


@pytest.fixture
def comprobante_factory(empresa, establecimiento):
    def _fabricar(tipo, serie, cliente, items) -> Comprobante:
        return Comprobante(
            tipo=tipo,
            serie=serie,
            numero=1,
            moneda=Moneda.PEN,
            emisor=empresa,
            establecimiento=establecimiento,
            cliente=cliente,
            items=items,
        )

    return _fabricar
