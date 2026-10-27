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


@pytest.fixture(autouse=True)
def sin_servicios_externos(monkeypatch):
    """Las pruebas no salen a internet, aunque el .env tenga proveedores.

    Sin esto una prueba pasa o falla segun lo que haya configurado la
    maquina donde corre —y la que descubrio esto fue justamente una que
    esperaba «no hay servicio de tipo de cambio» y se encontro con uno real
    respondiendo. Quien necesite un proveedor, lo pone en su prueba.
    """
    from app.core.config import settings

    # Por patron y no por lista: la lista escrita a mano ya se quedo corta
    # una vez —al agregar el DNI— y la prueba se fue a internet sin que
    # nadie lo notara hasta que fallo por un motivo equivocado.
    for ajuste in type(settings).model_fields:
        if ajuste.endswith(("_API_URL", "_API_TOKEN")):
            monkeypatch.setattr(settings, ajuste, "")


@pytest.fixture(autouse=True)
def almacen_aislado(tmp_path, monkeypatch):
    """Ninguna prueba escribe en la carpeta de datos de verdad, ni en su respaldo.

    Antes los XML, constancias y certificados de las pruebas caían en
    storage/ del proyecto, con el RUC de prueba y desde el número 1: pisaron
    los XML de las boletas que se habían mandado a SUNAT beta, y como el .env
    del desarrollo tenía MINAT_RESPALDO_RUTA, también sus copias. Una prueba
    hasta borraba el XML de B001-00000001 al terminar.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "MINAT_ALMACEN", str(tmp_path / "storage"))
    monkeypatch.setattr(settings, "MINAT_RESPALDO_RUTA", "")


# Una llave Fernet válida que no protege nada: solo para pruebas.
LLAVE_MAESTRA_DE_PRUEBA = "ZmFrZS1sbGF2ZS1kZS1wcnVlYmEtMzItYnl0ZXMtISE="


@pytest.fixture(autouse=True)
def llave_maestra_de_prueba(monkeypatch):
    """Las pruebas cifran con una llave de prueba, nunca con la de la máquina.

    Antes tomaban MINAT_LLAVE_MAESTRA del .env de quien las corría: los
    secretos de prueba se cifraban con la llave real del desarrollo, y una
    prueba podía pasar o fallar según la máquina. Quien prueba el caso "sin
    llave" la vacía en su propia prueba.
    """
    from app.core.config import settings

    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", LLAVE_MAESTRA_DE_PRUEBA)


@pytest.fixture
def sesion(tmp_path, monkeypatch):
    """Base de datos limpia por prueba, en un archivo temporal."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.database import Base, registrar_modelos

    motor = create_engine(
        f"sqlite:///{tmp_path / 'prueba.db'}", connect_args={"check_same_thread": False}
    )
    # Todos los modelos, no una lista escrita a mano: una tabla nueva que
    # alguien olvide agregar acá se convierte en una prueba que falla por
    # un motivo que no tiene nada que ver con lo que prueba.
    registrar_modelos()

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
