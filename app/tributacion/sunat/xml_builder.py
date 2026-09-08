"""Generación del XML UBL 2.1 de la boleta/factura electrónica.

El orden de los elementos sigue literalmente el ejemplo oficial de la guía
SUNAT (sección 1.4.A de la guía de la boleta): UBL es sensible al orden y un
elemento fuera de secuencia invalida el documento contra el XSD.

Este módulo NO firma. Deja el contenedor ext:UBLExtensions vacío, que es donde
el Hito 4 insertará la firma digital ds:Signature.
"""

from decimal import Decimal
from xml.etree import ElementTree as ET

from app.tributacion.domain.comprobante import ComprobanteCalculado
from app.tributacion.domain.enums import TipoAfectacionIGV, TipoComprobante
from app.tributacion.domain.item import ItemCalculado
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.numero_letras import monto_en_letras

ID_FIRMA = "SignatureMINAT"
_DECIMALES_UNITARIOS = 10

_BASE_POR_AFECTACION = {
    TipoAfectacionIGV.GRAVADO: "total_gravado",
    TipoAfectacionIGV.EXONERADO: "total_exonerado",
    TipoAfectacionIGV.INAFECTO: "total_inafecto",
    TipoAfectacionIGV.EXPORTACION: "total_exportacion",
}


def _registrar_prefijos(raiz_ns: str = cat.NS_INVOICE) -> None:
    ET.register_namespace("", raiz_ns)
    ET.register_namespace("cac", cat.NS_CAC)
    ET.register_namespace("cbc", cat.NS_CBC)
    ET.register_namespace("ext", cat.NS_EXT)
    ET.register_namespace("ds", cat.NS_DS)


def _sin_vacios(atributos: dict) -> dict:
    return {clave: valor for clave, valor in atributos.items() if valor is not None}


def _cbc(padre: ET.Element, nombre: str, texto: str | None = None, **atributos) -> ET.Element:
    elemento = ET.SubElement(padre, f"{{{cat.NS_CBC}}}{nombre}", _sin_vacios(atributos))
    if texto is not None:
        elemento.text = texto
    return elemento


def _cac(padre: ET.Element, nombre: str) -> ET.Element:
    return ET.SubElement(padre, f"{{{cat.NS_CAC}}}{nombre}")


def importe(valor: Decimal) -> str:
    """Formato n(12,2): siempre dos decimales."""
    return f"{valor:.2f}"


def tasa_de_cambio(valor: Decimal) -> str:
    """Formato del tipo de cambio: tres decimales, como lo publica SUNAT."""
    return f"{valor:.3f}"


def cifra_unitaria(valor: Decimal) -> str:
    """Formato n(12,10): hasta 10 decimales, conservando siempre dos.

    Se recortan los ceros sobrantes pero nunca por debajo de dos decimales:
    un importe monetario se escribe "30.00", no "30".
    """
    texto = f"{valor:.{_DECIMALES_UNITARIOS}f}"
    entero, _, decimales = texto.partition(".")
    decimales = decimales.rstrip("0").ljust(2, "0")
    return f"{entero}.{decimales}"


def numeracion(calculado: ComprobanteCalculado) -> str:
    """cbc:ID del documento: serie y correlativo de 8 dígitos."""
    comprobante = calculado.comprobante
    return f"{comprobante.serie}-{comprobante.numero:08d}"


def nombre_archivo(calculado: ComprobanteCalculado) -> str:
    """Nomenclatura SUNAT: RUC-TipoDocumento-Serie-Correlativo.xml"""
    comprobante = calculado.comprobante
    return (
        f"{comprobante.emisor.ruc}-{comprobante.tipo.value}-"
        f"{comprobante.serie}-{comprobante.numero:08d}.xml"
    )


class UBLInvoiceBuilder:
    """Construye el árbol XML UBL 2.1 de un comprobante ya calculado.

    La nota de crédito hereda de acá (`UBLCreditNoteBuilder`): comparten el
    emisor, el adquirente, los impuestos, los totales y la línea, que son
    idénticos, y se separan solo en lo que de verdad cambia. Duplicar este
    archivo para la nota habría significado corregir cada error dos veces.
    """

    RAIZ_NS = cat.NS_INVOICE
    RAIZ = "Invoice"
    LINEA = "InvoiceLine"
    CANTIDAD = "InvoicedQuantity"

    def construir(self, calculado: ComprobanteCalculado) -> ET.Element:
        _registrar_prefijos(self.RAIZ_NS)
        comprobante = calculado.comprobante
        moneda = comprobante.moneda.value

        raiz = ET.Element(f"{{{self.RAIZ_NS}}}{self.RAIZ}", dict(cat.NS_DECORATIVOS))

        self._extensiones(raiz)
        _cbc(raiz, "UBLVersionID", cat.UBL_VERSION_ID)
        _cbc(raiz, "CustomizationID", cat.CUSTOMIZATION_ID)
        self._perfil(raiz, calculado)
        _cbc(raiz, "ID", numeracion(calculado))
        _cbc(raiz, "IssueDate", comprobante.fecha_emision.isoformat())
        _cbc(raiz, "IssueTime", comprobante.hora_emision.isoformat())
        self._tipo_documento(raiz, calculado)
        _cbc(
            raiz,
            "Note",
            monto_en_letras(calculado.totales.importe_total, comprobante.moneda),
            languageLocaleID=cat.LEYENDA_MONTO_EN_LETRAS,
        )
        _cbc(
            raiz,
            "DocumentCurrencyCode",
            moneda,
            listID=cat.MONEDA_LISTA_ID,
            listName=cat.MONEDA_LISTA_NOMBRE,
            listAgencyName=cat.AGENCIA_UNECE,
        )

        self._referencias(raiz, calculado)

        self._firma(raiz, calculado)
        self._emisor(raiz, calculado)
        self._adquirente(raiz, calculado)
        self._forma_pago(raiz, calculado)
        self._tipo_cambio(raiz, calculado)
        self._impuestos_documento(raiz, calculado, moneda)
        self._totales(raiz, calculado, moneda)
        for orden, item in enumerate(calculado.items, start=1):
            self._linea(raiz, orden, item, moneda)

        return raiz

    def _perfil(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        _cbc(
            raiz,
            "ProfileID",
            calculado.comprobante.tipo_operacion.value,
            schemeName=cat.LISTA_TIPO_OPERACION,
            schemeAgencyName=cat.AGENCIA_SUNAT,
            schemeURI=cat.URI_CATALOGO_TIPO_OPERACION,
        )

    def _tipo_documento(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        _cbc(
            raiz,
            "InvoiceTypeCode",
            calculado.comprobante.tipo.value,
            # El tipo de operación (catálogo 51) viaja como @listID.
            # El ejemplo de 2017 lo pone en cbc:ProfileID, pero las reglas
            # vigentes lo exigen aquí (ERROR 3205) y ya no mencionan ProfileID.
            listID=calculado.comprobante.tipo_operacion.value,
            listAgencyName=cat.AGENCIA_SUNAT,
            listName=cat.LISTA_TIPO_DOCUMENTO,
            listURI=cat.URI_CATALOGO_01,
        )

    def _referencias(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        """Solo la nota de crédito apunta a otro documento."""
        return

    def _extensiones(self, raiz: ET.Element) -> None:
        """Contenedor vacío donde el Hito 4 colocará ds:Signature."""
        extensiones = ET.SubElement(raiz, f"{{{cat.NS_EXT}}}UBLExtensions")
        extension = ET.SubElement(extensiones, f"{{{cat.NS_EXT}}}UBLExtension")
        ET.SubElement(extension, f"{{{cat.NS_EXT}}}ExtensionContent")

    def _firma(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        emisor = calculado.comprobante.emisor
        firma = _cac(raiz, "Signature")
        _cbc(firma, "ID", ID_FIRMA)
        signatario = _cac(firma, "SignatoryParty")
        identificacion = _cac(signatario, "PartyIdentification")
        _cbc(identificacion, "ID", emisor.ruc)
        nombre = _cac(signatario, "PartyName")
        _cbc(nombre, "Name", emisor.razon_social)
        adjunto = _cac(firma, "DigitalSignatureAttachment")
        referencia = _cac(adjunto, "ExternalReference")
        _cbc(referencia, "URI", f"#{ID_FIRMA}")

    def _emisor(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        """Emisor con la estructura que exigen las reglas vigentes.

        El ejemplo de la guía de 2017 pone el RUC en cac:PartyTaxScheme,
        pero las reglas de validación piden cac:PartyIdentification/cbc:ID
        con @schemeID='6' (ERROR 1008/1007) y la razón social en
        cac:PartyLegalEntity/cbc:RegistrationName (ERROR 1037). Enviado a
        beta con la forma antigua, SUNAT responde 1008.
        """
        comprobante = calculado.comprobante
        emisor = comprobante.emisor
        proveedor = _cac(raiz, "AccountingSupplierParty")
        parte = _cac(proveedor, "Party")

        identificacion = _cac(parte, "PartyIdentification")
        _cbc(
            identificacion,
            "ID",
            emisor.ruc,
            schemeID="6",
            schemeName=cat.LISTA_DOCUMENTO_IDENTIDAD,
            schemeAgencyName=cat.AGENCIA_SUNAT,
            schemeURI=cat.URI_CATALOGO_06,
        )

        nombre_parte = _cac(parte, "PartyName")
        _cbc(nombre_parte, "Name", emisor.nombre_comercial or emisor.razon_social)

        legal = _cac(parte, "PartyLegalEntity")
        _cbc(legal, "RegistrationName", emisor.razon_social)
        direccion = _cac(legal, "RegistrationAddress")
        # ERROR 3030: obligatorio cuando la serie no empieza con número.
        _cbc(direccion, "AddressTypeCode", comprobante.establecimiento.codigo)

    def _adquirente(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        """Adquirente: PartyIdentification (ERROR 2014/2015) y RegistrationName
        (ERROR 2021), igual que el emisor."""
        cliente = calculado.comprobante.cliente
        adquirente = _cac(raiz, "AccountingCustomerParty")
        parte = _cac(adquirente, "Party")

        identificacion = _cac(parte, "PartyIdentification")
        _cbc(
            identificacion,
            "ID",
            cliente.numero_documento,
            schemeID=cliente.tipo_documento.value,
            schemeName=cat.LISTA_DOCUMENTO_IDENTIDAD,
            schemeAgencyName=cat.AGENCIA_SUNAT,
            schemeURI=cat.URI_CATALOGO_06,
        )

        legal = _cac(parte, "PartyLegalEntity")
        _cbc(legal, "RegistrationName", cliente.nombre_razon_social)

    def _forma_pago(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        """cac:PaymentTerms, obligatorio en facturas desde el 01/09/2021.

        Lo exige la RS 193-2020/SUNAT. La guía XML de 2017 es anterior a esa
        obligación y por eso no lo documenta. Va después de
        cac:AccountingCustomerParty y antes de cac:TaxTotal.

        La boleta no está alcanzada por esa resolución, así que no se emite.
        """
        if calculado.comprobante.tipo != TipoComprobante.FACTURA:
            return
        condiciones = _cac(raiz, "PaymentTerms")
        _cbc(condiciones, "ID", "FormaPago")
        _cbc(condiciones, "PaymentMeansID", calculado.comprobante.forma_pago.value)

    def _tipo_cambio(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        """cac:PaymentExchangeRate: a cuánto se convirtió a soles.

        Solo aparece cuando se cobró en otra moneda. En una venta en soles no
        existe: no hay conversión que declarar.

        Va después de cac:PaymentTerms y antes de cac:TaxTotal, que es el
        orden que impone el esquema UBL 2.1 — el mismo motivo por el que la
        condición de pago va donde va.
        """
        comprobante = calculado.comprobante
        if comprobante.tipo_cambio is None:
            return
        cambio = _cac(raiz, "PaymentExchangeRate")
        _cbc(cambio, "SourceCurrencyCode", comprobante.moneda.value)
        _cbc(cambio, "TargetCurrencyCode", cat.MONEDA_NACIONAL)
        _cbc(cambio, "CalculationRate", tasa_de_cambio(comprobante.tipo_cambio))
        _cbc(cambio, "Date", comprobante.fecha_emision.isoformat())

    def _impuestos_documento(
        self, raiz: ET.Element, calculado: ComprobanteCalculado, moneda: str
    ) -> None:
        totales = calculado.totales
        total = _cac(raiz, "TaxTotal")
        _cbc(total, "TaxAmount", importe(totales.total_igv), currencyID=moneda)

        for afectacion, campo in _BASE_POR_AFECTACION.items():
            base = getattr(totales, campo)
            if base <= 0:
                continue
            tributo = cat.TRIBUTO_POR_AFECTACION[afectacion]
            impuesto = (
                totales.total_igv if afectacion == TipoAfectacionIGV.GRAVADO else Decimal("0.00")
            )
            subtotal = _cac(total, "TaxSubtotal")
            _cbc(subtotal, "TaxableAmount", importe(base), currencyID=moneda)
            _cbc(subtotal, "TaxAmount", importe(impuesto), currencyID=moneda)
            categoria = _cac(subtotal, "TaxCategory")
            _cbc(
                categoria,
                "ID",
                tributo.categoria,
                schemeID=cat.ESQUEMA_CATEGORIA_IMPUESTO,
                schemeName=cat.NOMBRE_CATEGORIA_IMPUESTO,
                schemeAgencyName=cat.AGENCIA_UNECE,
            )
            self._esquema_tributo(categoria, tributo)

    def _esquema_tributo(self, categoria: ET.Element, tributo: cat.TributoUBL) -> None:
        esquema = _cac(categoria, "TaxScheme")
        _cbc(
            esquema,
            "ID",
            tributo.codigo,
            schemeID=cat.ESQUEMA_TRIBUTO,
            schemeName=cat.NOMBRE_ESQUEMA_TRIBUTO,
            schemeAgencyName=cat.AGENCIA_SUNAT,
        )
        _cbc(esquema, "Name", tributo.nombre)
        _cbc(esquema, "TaxTypeCode", tributo.codigo_internacional)

    def _totales(self, raiz: ET.Element, calculado: ComprobanteCalculado, moneda: str) -> None:
        totales = calculado.totales
        legal = _cac(raiz, "LegalMonetaryTotal")
        _cbc(legal, "LineExtensionAmount", importe(totales.total_valor_venta), currencyID=moneda)
        _cbc(legal, "TaxInclusiveAmount", importe(totales.total_precio_venta), currencyID=moneda)
        # cbc:AllowanceTotalAmount NO se emite.
        #
        # Suma únicamente los descuentos que no afectan la base imponible:
        # los de línea con motivo '01' y los globales con motivo '03'. MINAT
        # solo produce descuentos '00' (sí afectan la base), así que el total
        # sería siempre cero, y la regla ERROR 2065 de SUNAT exige que este
        # importe sea "distinto de cero". El tag es opcional (0..1), de modo
        # que omitirlo es lo correcto.
        #
        # El ejemplo de la guía de 2017 lo declara en 0.00; las reglas de
        # validación vigentes (30.07.2026) lo rechazarían.
        _cbc(legal, "PayableAmount", importe(totales.importe_total), currencyID=moneda)

    def _linea(self, raiz: ET.Element, orden: int, item: ItemCalculado, moneda: str) -> None:
        linea = _cac(raiz, self.LINEA)
        _cbc(linea, "ID", str(orden))
        _cbc(
            linea,
            self.CANTIDAD,
            cifra_unitaria(item.cantidad),
            unitCode=item.unidad_medida.value,
            unitCodeListID=cat.UNIDAD_LISTA,
            unitCodeListAgencyName=cat.AGENCIA_UNECE,
        )
        _cbc(linea, "LineExtensionAmount", importe(item.valor_venta), currencyID=moneda)

        referencia = _cac(linea, "PricingReference")
        alternativo = _cac(referencia, "AlternativeConditionPrice")
        # ERROR 3270: SUNAT recalcula este precio como
        # (valor de venta + tributos del ítem) / cantidad. Con descuento de
        # línea, el precio de lista ya no cuadra: hay que declarar el efectivo.
        _cbc(
            alternativo,
            "PriceAmount",
            cifra_unitaria(item.precio_venta_unitario),
            currencyID=moneda,
        )
        _cbc(
            alternativo,
            "PriceTypeCode",
            cat.PRECIO_UNITARIO_CON_IGV,
            listName=cat.LISTA_TIPO_PRECIO,
            listAgencyName=cat.AGENCIA_SUNAT,
            listURI=cat.URI_CATALOGO_16,
        )

        if item.descuento_valor_venta > 0:
            cargo = _cac(linea, "AllowanceCharge")
            _cbc(cargo, "ChargeIndicator", "false")
            _cbc(
                cargo,
                "AllowanceChargeReasonCode",
                cat.DESCUENTO_AFECTA_BASE,
                listAgencyName=cat.AGENCIA_SUNAT,
                listName=cat.LISTA_CARGO_DESCUENTO,
                listURI=cat.URI_CATALOGO_53,
            )
            _cbc(cargo, "Amount", importe(item.descuento_valor_venta), currencyID=moneda)

        tributo = cat.TRIBUTO_POR_AFECTACION[item.afectacion_igv]
        total = _cac(linea, "TaxTotal")
        _cbc(total, "TaxAmount", importe(item.igv), currencyID=moneda)
        subtotal = _cac(total, "TaxSubtotal")
        _cbc(subtotal, "TaxableAmount", importe(item.valor_venta), currencyID=moneda)
        _cbc(subtotal, "TaxAmount", importe(item.igv), currencyID=moneda)
        categoria = _cac(subtotal, "TaxCategory")
        _cbc(
            categoria,
            "ID",
            tributo.categoria,
            schemeID=cat.ESQUEMA_CATEGORIA_IMPUESTO,
            schemeName=cat.NOMBRE_CATEGORIA_IMPUESTO,
            schemeAgencyName=cat.AGENCIA_UNECE,
        )
        _cbc(categoria, "Percent", importe(item.tasa_igv))
        _cbc(
            categoria,
            "TaxExemptionReasonCode",
            item.afectacion_igv.value,
            listAgencyName=cat.AGENCIA_SUNAT,
            listName=cat.LISTA_AFECTACION_IGV,
            listURI=cat.URI_CATALOGO_07,
        )
        self._esquema_tributo(categoria, tributo)

        detalle = _cac(linea, "Item")
        _cbc(detalle, "Description", item.descripcion)
        identificacion = _cac(detalle, "SellersItemIdentification")
        _cbc(identificacion, "ID", item.codigo)
        if item.codigo_sunat:
            clasificacion = _cac(detalle, "CommodityClassification")
            _cbc(
                clasificacion,
                "ItemClassificationCode",
                item.codigo_sunat,
                listID="UNSPSC",
                listAgencyName="GS1 US",
                listName="Item Classification",
            )

        precio = _cac(linea, "Price")
        _cbc(precio, "PriceAmount", cifra_unitaria(item.valor_unitario), currencyID=moneda)


class UBLCreditNoteBuilder(UBLInvoiceBuilder):
    """La nota de crédito: otro documento UBL, no una factura en negativo.

    Cambia menos de lo que parece:

    - la raíz es CreditNote, con su propio espacio de nombres;
    - no lleva ProfileID ni InvoiceTypeCode: el 07 va en el nombre del
      archivo y en la serie, no en el cuerpo;
    - aparecen cac:DiscrepancyResponse —el motivo, del catálogo 09— y
      cac:BillingReference —a qué documento apunta—, en ese orden y antes
      de la firma, porque el XSD de UBL los quiere ahí;
    - las líneas son cac:CreditNoteLine con cbc:CreditedQuantity.

    Los importes van en positivo. La nota no resta: declara cuánto se
    anula, y el signo lo pone el tipo de documento.
    """

    RAIZ_NS = cat.NS_CREDIT_NOTE
    RAIZ = "CreditNote"
    LINEA = "CreditNoteLine"
    CANTIDAD = "CreditedQuantity"

    def _perfil(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        return

    def _tipo_documento(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        return

    def _forma_pago(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        """La nota no tiene condición de pago: no es una venta."""
        return

    def _referencias(self, raiz: ET.Element, calculado: ComprobanteCalculado) -> None:
        nota = calculado.comprobante.nota
        afectado = nota.afectado.numeracion

        discrepancia = _cac(raiz, "DiscrepancyResponse")
        _cbc(discrepancia, "ReferenceID", afectado)
        _cbc(
            discrepancia,
            "ResponseCode",
            nota.tipo_nota.value,
            listAgencyName=cat.AGENCIA_SUNAT,
            listName=cat.LISTA_TIPO_NOTA_CREDITO,
            listURI=cat.URI_CATALOGO_09,
        )
        _cbc(discrepancia, "Description", nota.motivo)

        facturacion = _cac(raiz, "BillingReference")
        referencia = _cac(facturacion, "InvoiceDocumentReference")
        _cbc(referencia, "ID", afectado)
        _cbc(
            referencia,
            "DocumentTypeCode",
            nota.afectado.tipo.value,
            listAgencyName=cat.AGENCIA_SUNAT,
            listName=cat.LISTA_TIPO_DOCUMENTO,
            listURI=cat.URI_CATALOGO_01,
        )


def generar_xml(calculado: ComprobanteCalculado) -> str:
    """Devuelve el XML UBL 2.1 del comprobante como texto.

    El constructor lo elige el tipo: una nota de crédito no se arma con el
    mismo esquema que la venta que corrige.
    """
    constructor = (
        UBLCreditNoteBuilder() if calculado.comprobante.es_nota_credito else UBLInvoiceBuilder()
    )
    raiz = constructor.construir(calculado)
    ET.indent(raiz, space="  ")
    cuerpo = ET.tostring(raiz, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n{cuerpo}\n'


__all__ = [
    "ID_FIRMA",
    "UBLCreditNoteBuilder",
    "UBLInvoiceBuilder",
    "cifra_unitaria",
    "generar_xml",
    "importe",
    "nombre_archivo",
    "numeracion",
]
