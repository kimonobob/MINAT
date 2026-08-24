from decimal import Decimal

import pytest

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.comprobante import Comprobante
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.enums import (
    Moneda,
    TipoAfectacionIGV,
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


# --- base de datos y negocio autenticado -----------------------------------


@pytest.fixture
def sesion(tmp_path, monkeypatch):
    """Base de datos limpia por prueba, en un archivo temporal."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.database import Base

    motor = create_engine(
        f"sqlite:///{tmp_path / 'prueba.db'}", connect_args={"check_same_thread": False}
    )
    from app.negocios import modelos  # noqa: F401  (registra las tablas)

    Base.metadata.create_all(bind=motor)
    Fabrica = sessionmaker(bind=motor, autoflush=False, expire_on_commit=False)
    abierta = Fabrica()
    try:
        yield abierta
    finally:
        abierta.close()
        motor.dispose()


@pytest.fixture
def negocio_y_llave(sesion):
    """El chifa dado de alta, con su llave de acceso."""
    from app.negocios.servicio import crear_negocio

    creado = crear_negocio(
        sesion,
        ruc=RUC_FICTICIO,
        razon_social="Restaurant El Sabor SAC",
        nombre_comercial="El Sabor",
        direccion="Av. Los Proceres 123",
        ubigeo="150101",
        departamento="LIMA",
        provincia="LIMA",
        distrito="SAN ISIDRO",
        codigo_establecimiento="0001",
    )
    return creado.negocio, creado.llave


@pytest.fixture
def negocio(negocio_y_llave):
    return negocio_y_llave[0]


@pytest.fixture
def cliente_api(sesion, negocio_y_llave):
    """TestClient que ya viaja autenticado como el chifa."""
    from fastapi.testclient import TestClient

    from app.core.database import obtener_sesion
    from app.main import app

    app.dependency_overrides[obtener_sesion] = lambda: sesion
    cliente = TestClient(app)
    cliente.headers.update({"Authorization": f"Bearer {negocio_y_llave[1]}"})
    try:
        yield cliente
    finally:
        app.dependency_overrides.clear()


@pytest.fixture
def cliente_sin_llave(sesion):
    """TestClient sin cabecera de autorización."""
    from fastapi.testclient import TestClient

    from app.core.database import obtener_sesion
    from app.main import app

    app.dependency_overrides[obtener_sesion] = lambda: sesion
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def solicitud_boleta(**cambios) -> dict:
    """Cuerpo de una boleta: sin emisor, sin establecimiento, sin número."""
    cuerpo = {
        "tipo": "03",
        "serie": "B001",
        "moneda": "PEN",
        "cliente": {
            "tipo_documento": "1",
            "numero_documento": DNI_FICTICIO,
            "nombre_razon_social": "Cliente General",
        },
        "items": [
            {
                "codigo": "P001",
                "descripcion": "Lomo Saltado",
                "unidad_medida": "NIU",
                "cantidad": "1",
                "precio_unitario": "118.00",
                "afectacion_igv": "10",
            }
        ],
    }
    cuerpo.update(cambios)
    return cuerpo
