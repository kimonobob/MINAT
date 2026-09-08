"""Valida el XML generado contra el XSD oficial de SUNAT.

Es la prueba estructural más fuerte que MINAT puede hacer sin conectarse:
si el documento no pasa este esquema, SUNAT lo rechaza sin siquiera mirar
el contenido tributario.

Los esquemas viven en `schemas/ubl21/` y provienen del "Archivo XSD 2.1"
(28/02/2022) publicado en https://cpe.sunat.gob.pe/guias-y-manuales

Nota sobre la firma: `ext:ExtensionContent` no admite estar vacío. Un
comprobante sin firmar es, por definición, un documento incompleto y NO
valida contra el XSD; eso es correcto y esperado. Estas pruebas insertan
una firma de mentira con la forma que exige xmldsig para poder verificar
todo lo demás. El Hito 4 pondrá la firma real en ese mismo lugar.
"""

from decimal import Decimal
from pathlib import Path

import pytest

from app.tributacion.domain.enums import (
    Moneda,
    TipoAfectacionIGV,
    TipoComprobante,
    TipoDocumentoIdentidad,
)
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.xml_builder import generar_xml
from tests.conftest import construir_cliente, construir_item

etree = pytest.importorskip(
    "lxml.etree",
    reason="lxml es dependencia de desarrollo: pip install -r requirements-dev.txt",
)

RUTA_XSD = (
    Path(__file__).resolve().parent.parent / "schemas" / "ubl21" / "maindoc" / "UBL-Invoice-2.1.xsd"
)

ALGORITMO_C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ALGORITMO_RSA_SHA1 = "http://www.w3.org/2000/09/xmldsig#rsa-sha1"
ALGORITMO_ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"
ALGORITMO_SHA1 = "http://www.w3.org/2000/09/xmldsig#sha1"


@pytest.fixture(scope="module")
def esquema_oficial():
    if not RUTA_XSD.exists():  # pragma: no cover - solo si falta el fixture
        pytest.skip(f"Falta el esquema oficial en {RUTA_XSD}")
    return etree.XMLSchema(etree.parse(str(RUTA_XSD)))


def _firmar_de_mentira(documento) -> None:
    """Rellena ext:ExtensionContent con la forma que exige xmldsig.

    No firma nada: solo reproduce la estructura para que el XSD pueda
    evaluar el resto del comprobante.
    """
    ds = f"{{{cat.NS_DS}}}"
    contenido = documento.find(f".//{{{cat.NS_EXT}}}ExtensionContent")
    firma = etree.SubElement(contenido, f"{ds}Signature")
    firma.set("Id", "SignatureMINAT")

    info = etree.SubElement(firma, f"{ds}SignedInfo")
    etree.SubElement(info, f"{ds}CanonicalizationMethod").set("Algorithm", ALGORITMO_C14N)
    etree.SubElement(info, f"{ds}SignatureMethod").set("Algorithm", ALGORITMO_RSA_SHA1)

    referencia = etree.SubElement(info, f"{ds}Reference")
    referencia.set("URI", "")
    transformaciones = etree.SubElement(referencia, f"{ds}Transforms")
    etree.SubElement(transformaciones, f"{ds}Transform").set("Algorithm", ALGORITMO_ENVELOPED)
    etree.SubElement(referencia, f"{ds}DigestMethod").set("Algorithm", ALGORITMO_SHA1)
    etree.SubElement(referencia, f"{ds}DigestValue").text = "MENTIRA="

    etree.SubElement(firma, f"{ds}SignatureValue").text = "MENTIRA="
    clave = etree.SubElement(firma, f"{ds}KeyInfo")
    datos = etree.SubElement(clave, f"{ds}X509Data")
    etree.SubElement(datos, f"{ds}X509Certificate").text = "MENTIRA="


def documento_de(comprobante, firmado: bool = True):
    xml = generar_xml(TaxCalculator().calcular(comprobante))
    documento = etree.fromstring(xml.encode("utf-8"))
    if firmado:
        _firmar_de_mentira(documento)
    return documento


def exigir_valido(esquema, documento, contexto: str) -> None:
    if not esquema.validate(documento):
        detalle = "\n".join(f"  linea {e.line}: {e.message}" for e in esquema.error_log)
        pytest.fail(f"{contexto} no valida contra el XSD oficial:\n{detalle}")


# --- casos reales del chifa -----------------------------------------------


def test_boleta_simple_valida(esquema_oficial, comprobante_factory, cliente_dni):
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
    )
    exigir_valido(esquema_oficial, documento_de(comprobante), "Boleta simple")


def test_boleta_con_varias_afectaciones_valida(esquema_oficial, comprobante_factory, cliente_dni):
    items = [
        construir_item(precio_unitario="30.00", cantidad="2", descuento="5.00"),
        construir_item(
            codigo="P002",
            descripcion="Pan de Tres Puntas",
            precio_unitario="5.00",
            cantidad="3",
            afectacion_igv=TipoAfectacionIGV.EXONERADO,
        ),
        construir_item(
            codigo="P003",
            descripcion="Agua Mineral",
            precio_unitario="3.00",
            afectacion_igv=TipoAfectacionIGV.INAFECTO,
        ),
    ]
    comprobante = comprobante_factory(TipoComprobante.BOLETA, "B001", cliente_dni, items)
    exigir_valido(
        esquema_oficial, documento_de(comprobante), "Boleta con gravado/exonerado/inafecto"
    )


def test_factura_con_forma_de_pago_valida(esquema_oficial, comprobante_factory, cliente_ruc):
    item = construir_item()
    item.codigo_sunat = "50191500"
    comprobante = comprobante_factory(TipoComprobante.FACTURA, "F001", cliente_ruc, [item])
    exigir_valido(esquema_oficial, documento_de(comprobante), "Factura con PaymentTerms")


def test_boleta_a_cliente_generico_valida(esquema_oficial, comprobante_factory):
    generico = construir_cliente(TipoDocumentoIdentidad.NO_DOMICILIADO_SIN_RUC, "0")
    comprobante = comprobante_factory(TipoComprobante.BOLETA, "B001", generico, [construir_item()])
    exigir_valido(esquema_oficial, documento_de(comprobante), "Boleta a cliente generico")


def test_comprobante_en_dolares_valida(esquema_oficial, comprobante_factory, cliente_ruc):
    """Una factura en dolares lleva el tipo de cambio, y el esquema lo acepta.

    Es factura y no boleta porque una boleta en moneda extranjera no se puede
    informar: el resumen diario va en soles. Y lleva tipo de cambio porque sin
    el SUNAT no sabe cuanto se tributo — este caso es el que comprueba que
    cac:PaymentExchangeRate esta donde el esquema lo espera, que es entre
    cac:PaymentTerms y cac:TaxTotal.
    """
    comprobante = comprobante_factory(
        TipoComprobante.FACTURA, "F001", cliente_ruc, [construir_item()]
    ).model_copy(update={"moneda": Moneda.USD, "tipo_cambio": Decimal("3.756")})
    documento = documento_de(comprobante)
    exigir_valido(esquema_oficial, documento, "Factura en dolares")
    cambio = documento.find(f"{{{cat.NS_CAC}}}PaymentExchangeRate")
    assert cambio is not None, "la factura en dolares tiene que declarar el tipo de cambio"
    assert cambio.findtext(f"{{{cat.NS_CBC}}}CalculationRate") == "3.756"
    assert cambio.findtext(f"{{{cat.NS_CBC}}}SourceCurrencyCode") == "USD"
    assert cambio.findtext(f"{{{cat.NS_CBC}}}TargetCurrencyCode") == "PEN"


def test_una_venta_en_soles_no_lleva_tipo_de_cambio(
    esquema_oficial, comprobante_factory, cliente_dni
):
    """No hay conversion que declarar: el bloque no debe aparecer."""
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
    )
    documento = documento_de(comprobante)
    assert documento.find(f"{{{cat.NS_CAC}}}PaymentExchangeRate") is None


def test_comprobante_con_muchas_lineas_valida(esquema_oficial, comprobante_factory, cliente_dni):
    items = [
        construir_item(codigo=f"P{n:03d}", descripcion=f"Plato {n}", precio_unitario="18.00")
        for n in range(1, 21)
    ]
    comprobante = comprobante_factory(TipoComprobante.BOLETA, "B001", cliente_dni, items)
    exigir_valido(esquema_oficial, documento_de(comprobante), "Boleta de 20 lineas")


def test_cantidad_decimal_valida(esquema_oficial, comprobante_factory, cliente_dni):
    items = [construir_item(cantidad=Decimal("0.750"), precio_unitario="42.00")]
    comprobante = comprobante_factory(TipoComprobante.BOLETA, "B001", cliente_dni, items)
    exigir_valido(esquema_oficial, documento_de(comprobante), "Boleta con cantidad decimal")


# --- el documento sin firmar NO debe validar -------------------------------


def test_sin_firma_no_valida_y_eso_es_correcto(esquema_oficial, comprobante_factory, cliente_dni):
    """ext:ExtensionContent no admite estar vacío.

    Un comprobante sin firmar es un artefacto intermedio: SUNAT nunca lo
    recibe así. Este test fija esa expectativa para que nadie confunda el
    XML del Hito 3 con un documento listo para enviar.
    """
    comprobante = comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
    )
    documento = documento_de(comprobante, firmado=False)
    assert not esquema_oficial.validate(documento)
    fallos = [e.message for e in esquema_oficial.error_log]
    assert len(fallos) == 1, f"El único fallo debe ser la firma, se hallaron: {fallos}"
    assert "ExtensionContent" in fallos[0]
