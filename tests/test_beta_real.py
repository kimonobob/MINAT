"""Envío real contra el servicio beta de SUNAT.

No corre con la suite normal: toca la red y depende de que el servicio de
SUNAT esté disponible. Para ejecutarla:

    pytest -m beta

Necesita un certificado en `storage/certificates/pruebas.pfx`; si falta, se
genera con `python -m scripts.certificado_pruebas --ruc 20123456789`. En beta
SUNAT no exige un certificado registrado (manual del programador, 2.3).

Cada corrida usa un correlativo derivado de la hora para no repetir número.
"""

import time
from decimal import Decimal
from pathlib import Path

import pytest

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.comprobante import Comprobante
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.enums import (
    TipoAfectacionIGV,
    TipoComprobante,
    TipoDocumentoIdentidad,
    UnidadMedida,
)
from app.tributacion.domain.item import ComprobanteItem
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat.cliente_soap import ClienteSunat, Credenciales
from app.tributacion.sunat.empaquetado import empaquetar, extraer_xml, nombre_zip
from app.tributacion.sunat.firma import CertificadoDigital, firmar_xml
from app.tributacion.sunat.xml_builder import generar_xml, nombre_archivo

pytestmark = pytest.mark.beta

etree = pytest.importorskip("lxml.etree")

RUC = "20123456789"
CERTIFICADO = Path("storage/certificates/pruebas.pfx")
CBC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2}"
CAC = "{urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2}"


@pytest.fixture(scope="module")
def certificado() -> CertificadoDigital:
    if not CERTIFICADO.exists():
        pytest.skip(
            f"Falta {CERTIFICADO}. Generalo con: "
            "python -m scripts.certificado_pruebas --ruc 20123456789"
        )
    return CertificadoDigital.desde_pfx(CERTIFICADO, "minat")


def correlativo() -> int:
    """Número distinto en cada corrida para no reenviar el mismo comprobante."""
    return int(time.time()) % 90_000_000 + 1


def emisor() -> EmpresaEmisora:
    return EmpresaEmisora(
        ruc=RUC,
        razon_social="CHIFA CUATRO DRAGONES SAC",
        nombre_comercial="Chifa Cuatro Dragones",
        direccion="Jr. Lima 123",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    )


def establecimiento() -> Establecimiento:
    return Establecimiento(
        codigo="0001",
        nombre="Local Jr. Lima",
        direccion="Jr. Lima 123",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
    )


def enviar(comprobante: Comprobante, certificado: CertificadoDigital):
    calculado = TaxCalculator().calcular(comprobante)
    firmado = firmar_xml(generar_xml(calculado), certificado)
    archivo = nombre_archivo(calculado)
    respuesta = ClienteSunat(Credenciales.beta(RUC)).enviar_comprobante(
        nombre_zip(archivo), empaquetar(archivo, firmado)
    )
    _, cdr = extraer_xml(respuesta.contenido_zip)
    return etree.fromstring(cdr)


def exigir_aceptado(cdr) -> None:
    respuesta = cdr.find(f".//{CAC}DocumentResponse/{CAC}Response")
    codigo = respuesta.find(f"{CBC}ResponseCode").text
    descripcion = respuesta.find(f"{CBC}Description").text
    observaciones = [nota.text for nota in cdr.findall(f".//{CBC}Note")]
    assert codigo == "0", f"SUNAT respondió {codigo}: {descripcion}"
    assert not observaciones, f"El CDR trae observaciones: {observaciones}"


def test_boleta_es_aceptada_sin_observaciones(certificado):
    comprobante = Comprobante(
        tipo=TipoComprobante.BOLETA,
        serie="B001",
        numero=correlativo(),
        emisor=emisor(),
        establecimiento=establecimiento(),
        cliente=Cliente(
            tipo_documento=TipoDocumentoIdentidad.DNI,
            numero_documento="12345678",
            nombre_razon_social="JUAN PEREZ QUISPE",
        ),
        items=[
            ComprobanteItem(
                codigo="P001",
                descripcion="Arroz Chaufa de Pollo",
                unidad_medida=UnidadMedida.NIU,
                cantidad=Decimal("2"),
                precio_unitario=Decimal("30.00"),
                afectacion_igv=TipoAfectacionIGV.GRAVADO,
            )
        ],
    )
    exigir_aceptado(enviar(comprobante, certificado))


def test_factura_con_descuento_exonerado_y_tildes_es_aceptada(certificado):
    """El caso completo: descuento de línea, dos afectaciones y ñ/tildes."""
    comprobante = Comprobante(
        tipo=TipoComprobante.FACTURA,
        serie="F001",
        numero=correlativo(),
        emisor=emisor(),
        establecimiento=establecimiento(),
        cliente=Cliente(
            tipo_documento=TipoDocumentoIdentidad.RUC,
            numero_documento="20987654321",
            nombre_razon_social="CLIENTE DE PRUEBA SAC",
        ),
        items=[
            ComprobanteItem(
                codigo="P001",
                descripcion="Ñoquis al Ají con Limón",
                unidad_medida=UnidadMedida.NIU,
                cantidad=Decimal("2"),
                precio_unitario=Decimal("30.00"),
                afectacion_igv=TipoAfectacionIGV.GRAVADO,
                descuento=Decimal("5.00"),
            ),
            ComprobanteItem(
                codigo="P002",
                descripcion="Pan de Tres Puntas",
                unidad_medida=UnidadMedida.NIU,
                cantidad=Decimal("3"),
                precio_unitario=Decimal("5.00"),
                afectacion_igv=TipoAfectacionIGV.EXONERADO,
            ),
        ],
    )
    exigir_aceptado(enviar(comprobante, certificado))
