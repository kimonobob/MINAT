"""XML UBL 2.1: estructura, orden y códigos contra la guía oficial de SUNAT."""

from decimal import Decimal
from xml.etree import ElementTree as ET

from app.tributacion.domain.enums import TipoAfectacionIGV, TipoComprobante
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.xml_builder import (
    cifra_unitaria,
    generar_xml,
    nombre_archivo,
    numeracion,
)
from tests.conftest import construir_item

CBC = f"{{{cat.NS_CBC}}}"
CAC = f"{{{cat.NS_CAC}}}"
EXT = f"{{{cat.NS_EXT}}}"

# Orden exacto de los hijos de /Invoice según el ejemplo 1.4.A de la guía.
ORDEN_OFICIAL = [
    "UBLExtensions",
    "UBLVersionID",
    "CustomizationID",
    "ProfileID",
    "ID",
    "IssueDate",
    "IssueTime",
    "InvoiceTypeCode",
    "Note",
    "DocumentCurrencyCode",
    "Signature",
    "AccountingSupplierParty",
    "AccountingCustomerParty",
    "TaxTotal",
    "LegalMonetaryTotal",
]


def construir_arbol(comprobante) -> ET.Element:
    return ET.fromstring(generar_xml(TaxCalculator().calcular(comprobante)))


def boleta(comprobante_factory, cliente_dni, items=None):
    return comprobante_factory(
        TipoComprobante.BOLETA, "B001", cliente_dni, items or [construir_item()]
    )


# --- estructura general ---------------------------------------------------


def test_el_orden_de_los_elementos_sigue_la_guia(comprobante_factory, cliente_dni):
    """UBL es sensible al orden: un elemento fuera de secuencia invalida el XSD."""
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    hijos = [hijo.tag.split("}")[1] for hijo in raiz]
    assert hijos == [*ORDEN_OFICIAL, "InvoiceLine"]


def test_declara_los_namespaces_del_ejemplo_oficial(comprobante_factory, cliente_dni):
    xml = generar_xml(TaxCalculator().calcular(boleta(comprobante_factory, cliente_dni)))
    for uri in (cat.NS_INVOICE, cat.NS_CAC, cat.NS_CBC, cat.NS_EXT):
        assert uri in xml
    for declaracion, uri in cat.NS_DECORATIVOS.items():
        assert f'{declaracion}="{uri}"' in xml


def test_el_xml_se_declara_utf8_y_no_lleva_mojibake(comprobante_factory, cliente_dni):
    xml = generar_xml(TaxCalculator().calcular(boleta(comprobante_factory, cliente_dni)))
    assert xml.startswith('<?xml version="1.0" encoding="UTF-8" standalone="no"?>')
    assert "Operación" in xml
    assert "Operaciรณn" not in xml


def test_contenedor_de_firma_presente_y_vacio(comprobante_factory, cliente_dni):
    """El Hito 4 insertará ds:Signature aquí; en el Hito 3 debe quedar vacío."""
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    contenido = raiz.find(f"{EXT}UBLExtensions/{EXT}UBLExtension/{EXT}ExtensionContent")
    assert contenido is not None
    assert len(contenido) == 0


def test_versiones_ubl_fijas(comprobante_factory, cliente_dni):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    assert raiz.find(f"{CBC}UBLVersionID").text == "2.1"
    assert raiz.find(f"{CBC}CustomizationID").text == "2.0"


# --- cabecera -------------------------------------------------------------


def test_numeracion_y_nombre_de_archivo(comprobante_factory, cliente_dni):
    calculado = TaxCalculator().calcular(boleta(comprobante_factory, cliente_dni))
    assert numeracion(calculado) == "B001-00000001"
    assert nombre_archivo(calculado) == "20123456789-03-B001-00000001.xml"


def test_tipo_de_documento_boleta_y_factura(comprobante_factory, cliente_dni, cliente_ruc):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    tipo = raiz.find(f"{CBC}InvoiceTypeCode")
    assert tipo.text == "03"
    assert tipo.attrib["listURI"] == cat.URI_CATALOGO_01

    factura = comprobante_factory(TipoComprobante.FACTURA, "F001", cliente_ruc, [construir_item()])
    assert construir_arbol(factura).find(f"{CBC}InvoiceTypeCode").text == "01"


def test_tipo_de_operacion_venta_interna(comprobante_factory, cliente_dni):
    perfil = construir_arbol(boleta(comprobante_factory, cliente_dni)).find(f"{CBC}ProfileID")
    assert perfil.text == "0101"
    assert perfil.attrib["schemeURI"] == cat.URI_CATALOGO_TIPO_OPERACION


def test_leyenda_1000_con_el_importe_en_letras(comprobante_factory, cliente_dni):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    nota = raiz.find(f"{CBC}Note")
    assert nota.attrib["languageLocaleID"] == cat.LEYENDA_MONTO_EN_LETRAS
    assert nota.text == "SON CIENTO DIECIOCHO CON 00/100 SOLES"


def test_emisor_y_adquirente(comprobante_factory, cliente_dni):
    """Estructura exigida por las reglas vigentes, no la de la guia de 2017.

    El RUC del emisor va en cac:PartyIdentification/cbc:ID con schemeID='6'
    (ERROR 1008/1007) y la razon social en PartyLegalEntity (ERROR 1037).
    Enviar la forma antigua (PartyTaxScheme) hace que SUNAT responda 1008.
    """
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))

    emisor = raiz.find(f"{CAC}AccountingSupplierParty/{CAC}Party")
    identificacion = emisor.find(f"{CAC}PartyIdentification/{CBC}ID")
    assert identificacion.text == "20123456789"
    assert identificacion.attrib["schemeID"] == "6"
    legal = emisor.find(f"{CAC}PartyLegalEntity")
    assert legal.find(f"{CBC}RegistrationName").text == "Restaurant El Sabor SAC"
    assert legal.find(f"{CAC}RegistrationAddress/{CBC}AddressTypeCode").text == "0001"

    cliente = raiz.find(f"{CAC}AccountingCustomerParty/{CAC}Party")
    documento = cliente.find(f"{CAC}PartyIdentification/{CBC}ID")
    assert documento.text == "12345678"
    assert documento.attrib["schemeID"] == "1"
    assert cliente.find(f"{CAC}PartyLegalEntity/{CBC}RegistrationName").text == (
        "Cliente de Prueba"
    )


def test_ya_no_se_emite_partytaxscheme(comprobante_factory, cliente_dni):
    """Las reglas vigentes no lo piden; se emite solo lo necesario."""
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    assert raiz.find(f"{CAC}AccountingSupplierParty/{CAC}Party/{CAC}PartyTaxScheme") is None
    assert raiz.find(f"{CAC}AccountingCustomerParty/{CAC}Party/{CAC}PartyTaxScheme") is None


# --- impuestos y totales --------------------------------------------------


def test_totales_del_documento_cuadran(comprobante_factory, cliente_dni):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    legal = raiz.find(f"{CAC}LegalMonetaryTotal")
    valor_venta = Decimal(legal.find(f"{CBC}LineExtensionAmount").text)
    precio_venta = Decimal(legal.find(f"{CBC}TaxInclusiveAmount").text)
    pagable = Decimal(legal.find(f"{CBC}PayableAmount").text)
    igv = Decimal(raiz.find(f"{CAC}TaxTotal/{CBC}TaxAmount").text)
    assert valor_venta + igv == precio_venta == pagable


def test_un_taxsubtotal_por_tributo_presente(comprobante_factory, cliente_dni):
    """Gravado usa el tributo 1000 (IGV) y exonerado el 9997 (EXO)."""
    items = [
        construir_item(precio_unitario="118.00"),
        construir_item(
            codigo="P002",
            precio_unitario="15.00",
            afectacion_igv=TipoAfectacionIGV.EXONERADO,
        ),
    ]
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni, items))
    subtotales = raiz.findall(f"{CAC}TaxTotal/{CAC}TaxSubtotal")
    leidos = {
        s.find(f"{CAC}TaxCategory/{CAC}TaxScheme/{CBC}ID").text: s.find(f"{CBC}TaxableAmount").text
        for s in subtotales
    }
    assert leidos == {"1000": "100.00", "9997": "15.00"}


def test_no_emite_taxsubtotal_de_tributos_sin_base(comprobante_factory, cliente_dni):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    assert len(raiz.findall(f"{CAC}TaxTotal/{CAC}TaxSubtotal")) == 1


def test_no_se_emite_allowancetotalamount(comprobante_factory, cliente_dni):
    """SUNAT (ERROR 2065) exige que este importe sea distinto de cero.

    Solo acumula descuentos que NO afectan la base ('01' de línea y '03'
    globales). MINAT solo genera descuentos '00', así que siempre daría
    cero: el tag es opcional y omitirlo es lo correcto.
    """
    items = [construir_item(precio_unitario="118.00", descuento="18.00")]
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni, items))
    legal = raiz.find(f"{CAC}LegalMonetaryTotal")
    assert legal.find(f"{CBC}AllowanceTotalAmount") is None


# --- líneas ---------------------------------------------------------------


def test_la_linea_lleva_precio_con_igv_y_valor_sin_igv(comprobante_factory, cliente_dni):
    """SUNAT exige las dos magnitudes: PriceAmount (sin IGV) y el alternativo (con IGV)."""
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    linea = raiz.find(f"{CAC}InvoiceLine")
    alternativo = linea.find(
        f"{CAC}PricingReference/{CAC}AlternativeConditionPrice/{CBC}PriceAmount"
    )
    assert alternativo.text == "118.00"
    tipo_precio = linea.find(
        f"{CAC}PricingReference/{CAC}AlternativeConditionPrice/{CBC}PriceTypeCode"
    )
    assert tipo_precio.text == cat.PRECIO_UNITARIO_CON_IGV
    assert linea.find(f"{CAC}Price/{CBC}PriceAmount").text == "100.00"


def test_afectacion_igv_del_item_va_en_taxexemptionreasoncode(comprobante_factory, cliente_dni):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    categoria = raiz.find(f"{CAC}InvoiceLine/{CAC}TaxTotal/{CAC}TaxSubtotal/{CAC}TaxCategory")
    assert categoria.find(f"{CBC}ID").text == "S"
    assert categoria.find(f"{CBC}Percent").text == "18.00"
    razon = categoria.find(f"{CBC}TaxExemptionReasonCode")
    assert razon.text == "10"
    assert razon.attrib["listURI"] == cat.URI_CATALOGO_07


def test_item_con_descuento_emite_allowancecharge(comprobante_factory, cliente_dni):
    items = [construir_item(precio_unitario="118.00", descuento="18.00")]
    linea = construir_arbol(boleta(comprobante_factory, cliente_dni, items)).find(
        f"{CAC}InvoiceLine"
    )
    cargo = linea.find(f"{CAC}AllowanceCharge")
    assert cargo.find(f"{CBC}ChargeIndicator").text == "false"
    # El descuento viaja sobre el valor de venta, no sobre el precio final.
    assert cargo.find(f"{CBC}Amount").text == "15.25"


def test_item_sin_descuento_no_emite_allowancecharge(comprobante_factory, cliente_dni):
    linea = construir_arbol(boleta(comprobante_factory, cliente_dni)).find(f"{CAC}InvoiceLine")
    assert linea.find(f"{CAC}AllowanceCharge") is None


def test_codigo_sunat_opcional_en_la_linea(comprobante_factory, cliente_dni):
    sin_codigo = construir_arbol(boleta(comprobante_factory, cliente_dni)).find(
        f"{CAC}InvoiceLine/{CAC}Item/{CAC}CommodityClassification"
    )
    assert sin_codigo is None

    item = construir_item()
    item.codigo_sunat = "50191500"
    con_codigo = construir_arbol(boleta(comprobante_factory, cliente_dni, [item])).find(
        f"{CAC}InvoiceLine/{CAC}Item/{CAC}CommodityClassification/{CBC}ItemClassificationCode"
    )
    assert con_codigo.text == "50191500"


def test_numero_de_orden_correlativo_por_linea(comprobante_factory, cliente_dni):
    items = [construir_item(), construir_item(codigo="P002"), construir_item(codigo="P003")]
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni, items))
    ordenes = [linea.find(f"{CBC}ID").text for linea in raiz.findall(f"{CAC}InvoiceLine")]
    assert ordenes == ["1", "2", "3"]


# --- formatos numéricos ---------------------------------------------------


def test_cifra_unitaria_conserva_minimo_dos_decimales():
    assert cifra_unitaria(Decimal("30")) == "30.00"
    assert cifra_unitaria(Decimal("30.5")) == "30.50"
    assert cifra_unitaria(Decimal("25.4237288136")) == "25.4237288136"


def test_importes_del_documento_siempre_con_dos_decimales(comprobante_factory, cliente_dni):
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    legal = raiz.find(f"{CAC}LegalMonetaryTotal")
    for etiqueta in ("LineExtensionAmount", "TaxInclusiveAmount", "PayableAmount"):
        assert legal.find(CBC + etiqueta).text.split(".")[1] != ""
        assert len(legal.find(CBC + etiqueta).text.split(".")[1]) == 2


# --- forma de pago (RS 193-2020) ------------------------------------------


def test_factura_declara_forma_de_pago(comprobante_factory, cliente_ruc):
    """Obligatoria en facturas desde el 01/09/2021 (RS 193-2020/SUNAT)."""
    factura = comprobante_factory(TipoComprobante.FACTURA, "F001", cliente_ruc, [construir_item()])
    raiz = construir_arbol(factura)
    condiciones = raiz.find(f"{CAC}PaymentTerms")
    assert condiciones.find(f"{CBC}ID").text == "FormaPago"
    assert condiciones.find(f"{CBC}PaymentMeansID").text == "Contado"


def test_forma_de_pago_va_justo_despues_del_adquirente(comprobante_factory, cliente_ruc):
    factura = comprobante_factory(TipoComprobante.FACTURA, "F001", cliente_ruc, [construir_item()])
    hijos = [hijo.tag.split("}")[1] for hijo in construir_arbol(factura)]
    assert hijos.index("PaymentTerms") == hijos.index("AccountingCustomerParty") + 1
    assert hijos.index("PaymentTerms") < hijos.index("TaxTotal")


def test_boleta_no_declara_forma_de_pago(comprobante_factory, cliente_dni):
    """La RS 193-2020 alcanza a la factura, no a la boleta."""
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni))
    assert raiz.find(f"{CAC}PaymentTerms") is None


# --- coherencia de línea ---------------------------------------------------


def test_la_diferencia_de_redondeo_por_linea_nunca_supera_un_centimo(
    comprobante_factory, cliente_dni
):
    """MINAT prioriza que caja cuadre exacto; el costo es 1 céntimo por línea.

    Este test acota ese costo: si alguna vez creciera, el XML dejaría de
    cuadrar contra la validación de línea de SUNAT y hay que enterarse aquí.
    """
    casos = [
        ("30.00", "2", "6.00"),
        ("118.00", "1", "18.00"),
        ("10.00", "3", "1.00"),
        ("33.33", "7", "5.55"),
        ("0.10", "999", "9.99"),
    ]
    for precio, cantidad, descuento in casos:
        items = [construir_item(precio_unitario=precio, cantidad=cantidad, descuento=descuento)]
        linea = construir_arbol(boleta(comprobante_factory, cliente_dni, items)).find(
            f"{CAC}InvoiceLine"
        )
        valor_venta = Decimal(linea.find(f"{CBC}LineExtensionAmount").text)
        unitario = Decimal(linea.find(f"{CAC}Price/{CBC}PriceAmount").text)
        rebaja = linea.find(f"{CAC}AllowanceCharge/{CBC}Amount")
        reconstruido = unitario * Decimal(cantidad) - Decimal(
            rebaja.text if rebaja is not None else "0"
        )
        assert abs(reconstruido - valor_venta) <= Decimal("0.01"), (
            f"precio {precio} x{cantidad} desc {descuento}: {reconstruido} vs {valor_venta}"
        )


def test_la_suma_de_lineas_cuadra_con_los_totales(comprobante_factory, cliente_dni):
    items = [
        construir_item(precio_unitario="30.00", cantidad="2"),
        construir_item(codigo="P002", precio_unitario="15.00", descuento="3.00"),
        construir_item(
            codigo="P003",
            precio_unitario="8.00",
            cantidad="3",
            afectacion_igv=TipoAfectacionIGV.EXONERADO,
        ),
    ]
    raiz = construir_arbol(boleta(comprobante_factory, cliente_dni, items))
    lineas = raiz.findall(f"{CAC}InvoiceLine")
    suma_valor = sum(Decimal(linea.find(f"{CBC}LineExtensionAmount").text) for linea in lineas)
    suma_igv = sum(Decimal(linea.find(f"{CAC}TaxTotal/{CBC}TaxAmount").text) for linea in lineas)
    legal = raiz.find(f"{CAC}LegalMonetaryTotal")
    assert suma_valor == Decimal(legal.find(f"{CBC}LineExtensionAmount").text)
    assert suma_igv == Decimal(raiz.find(f"{CAC}TaxTotal/{CBC}TaxAmount").text)


def test_el_descuento_de_linea_declara_su_motivo(comprobante_factory, cliente_dni):
    """SUNAT (ERROR 3073) exige el código de motivo del catálogo 53.

    '00' es el descuento que sí afecta la base imponible, que es lo que
    hace MINAT al rebajar el valor de venta.
    """
    items = [construir_item(precio_unitario="118.00", descuento="18.00")]
    cargo = construir_arbol(boleta(comprobante_factory, cliente_dni, items)).find(
        f"{CAC}InvoiceLine/{CAC}AllowanceCharge"
    )
    motivo = cargo.find(f"{CBC}AllowanceChargeReasonCode")
    assert motivo.text == "00"
    assert motivo.attrib["listURI"] == cat.URI_CATALOGO_53
    assert motivo.attrib["listAgencyName"] == cat.AGENCIA_SUNAT


def test_orden_dentro_del_descuento_de_linea(comprobante_factory, cliente_dni):
    """UBL fija la secuencia: indicador, motivo y recién el monto."""
    items = [construir_item(precio_unitario="118.00", descuento="18.00")]
    cargo = construir_arbol(boleta(comprobante_factory, cliente_dni, items)).find(
        f"{CAC}InvoiceLine/{CAC}AllowanceCharge"
    )
    assert [hijo.tag.split("}")[1] for hijo in cargo] == [
        "ChargeIndicator",
        "AllowanceChargeReasonCode",
        "Amount",
    ]
