"""XML del resumen diario de boletas (`SummaryDocuments`).

No es un `Invoice`: es un documento propio de SUNAT que reporta boletas ya
emitidas, con sus totales pero sin el detalle de ítems.

Estructura y orden tomados de la "Guía de elaboración de documentos XML -
Resumen diario de boletas de venta y notas electrónicas" (UBL 2.0, v2.0).

Diferencias con el Invoice que conviene tener presentes:

- La versión del UBL es **2.0** y el CustomizationID **1.1**, no 2.1 y 2.0.
- El emisor va con `cbc:CustomerAssignedAccountID` (RUC) y
  `cbc:AdditionalAccountID` (tipo de documento), no con PartyIdentification.
- Los totales por tipo de operación viajan como `sac:BillingPayment`
  repetido, distinguidos por `cbc:InstructionID`.
"""

from __future__ import annotations

from decimal import Decimal
from xml.etree import ElementTree as ET

from app.tributacion.domain.enums import TipoAfectacionIGV
from app.tributacion.domain.resumen import LineaResumen, ResumenDiario
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.xml_builder import ID_FIRMA, importe

NS_RESUMEN = "urn:sunat:names:specification:ubl:peru:schema:xsd:SummaryDocuments-1"
NS_SAC = "urn:sunat:names:specification:ubl:peru:schema:xsd:SunatAggregateComponents-1"

UBL_VERSION_RESUMEN = "2.0"
CUSTOMIZATION_RESUMEN = "1.1"

MONEDA_RESUMEN = "PEN"

# cbc:InstructionID de sac:BillingPayment: identifica qué total se informa.
TOTAL_GRAVADO = "01"
TOTAL_EXONERADO = "02"
TOTAL_INAFECTO = "03"
TOTAL_EXPORTACION = "04"
TOTAL_GRATUITO = "05"

_TOTALES = (
    (TOTAL_GRAVADO, "total_gravado"),
    (TOTAL_EXONERADO, "total_exonerado"),
    (TOTAL_INAFECTO, "total_inafecto"),
    (TOTAL_EXPORTACION, "total_exportacion"),
    (TOTAL_GRATUITO, "total_gratuito"),
)


def _registrar_prefijos() -> None:
    ET.register_namespace("", NS_RESUMEN)
    ET.register_namespace("sac", NS_SAC)
    ET.register_namespace("cac", cat.NS_CAC)
    ET.register_namespace("cbc", cat.NS_CBC)
    ET.register_namespace("ext", cat.NS_EXT)
    ET.register_namespace("ds", cat.NS_DS)


def _cbc(padre: ET.Element, nombre: str, texto: str | None = None, **atributos) -> ET.Element:
    elemento = ET.SubElement(
        padre,
        f"{{{cat.NS_CBC}}}{nombre}",
        {k: v for k, v in atributos.items() if v is not None},
    )
    if texto is not None:
        elemento.text = texto
    return elemento


def _cac(padre: ET.Element, nombre: str) -> ET.Element:
    return ET.SubElement(padre, f"{{{cat.NS_CAC}}}{nombre}")


def _sac(padre: ET.Element, nombre: str, texto: str | None = None, **atributos) -> ET.Element:
    elemento = ET.SubElement(
        padre,
        f"{{{NS_SAC}}}{nombre}",
        {k: v for k, v in atributos.items() if v is not None},
    )
    if texto is not None:
        elemento.text = texto
    return elemento


class ResumenBuilder:
    """Construye el árbol XML del resumen diario."""

    def construir(self, resumen: ResumenDiario) -> ET.Element:
        _registrar_prefijos()
        raiz = ET.Element(f"{{{NS_RESUMEN}}}SummaryDocuments", dict(cat.NS_DECORATIVOS))

        self._extensiones(raiz)
        _cbc(raiz, "UBLVersionID", UBL_VERSION_RESUMEN)
        _cbc(raiz, "CustomizationID", CUSTOMIZATION_RESUMEN)
        _cbc(raiz, "ID", resumen.identificador)
        _cbc(raiz, "ReferenceDate", resumen.fecha_emision.isoformat())
        _cbc(raiz, "IssueDate", resumen.fecha_generacion.isoformat())

        self._firma(raiz, resumen)
        self._emisor(raiz, resumen)
        for orden, linea in enumerate(resumen.lineas, start=1):
            self._linea(raiz, orden, linea)
        return raiz

    def _extensiones(self, raiz: ET.Element) -> None:
        extensiones = ET.SubElement(raiz, f"{{{cat.NS_EXT}}}UBLExtensions")
        extension = ET.SubElement(extensiones, f"{{{cat.NS_EXT}}}UBLExtension")
        ET.SubElement(extension, f"{{{cat.NS_EXT}}}ExtensionContent")

    def _firma(self, raiz: ET.Element, resumen: ResumenDiario) -> None:
        firma = _cac(raiz, "Signature")
        _cbc(firma, "ID", ID_FIRMA)
        signatario = _cac(firma, "SignatoryParty")
        identificacion = _cac(signatario, "PartyIdentification")
        _cbc(identificacion, "ID", resumen.emisor.ruc)
        nombre = _cac(signatario, "PartyName")
        _cbc(nombre, "Name", resumen.emisor.razon_social)
        adjunto = _cac(firma, "DigitalSignatureAttachment")
        referencia = _cac(adjunto, "ExternalReference")
        _cbc(referencia, "URI", f"#{ID_FIRMA}")

    def _emisor(self, raiz: ET.Element, resumen: ResumenDiario) -> None:
        proveedor = _cac(raiz, "AccountingSupplierParty")
        _cbc(proveedor, "CustomerAssignedAccountID", resumen.emisor.ruc)
        _cbc(proveedor, "AdditionalAccountID", "6")
        parte = _cac(proveedor, "Party")
        legal = _cac(parte, "PartyLegalEntity")
        _cbc(legal, "RegistrationName", resumen.emisor.razon_social)

    def _linea(self, raiz: ET.Element, orden: int, linea: LineaResumen) -> None:
        fila = _sac(raiz, "SummaryDocumentsLine")
        _cbc(fila, "LineID", str(orden))
        _cbc(fila, "DocumentTypeCode", linea.tipo.value)
        _cbc(fila, "ID", linea.numeracion)

        adquirente = _cac(fila, "AccountingCustomerParty")
        _cbc(adquirente, "CustomerAssignedAccountID", linea.cliente_numero_documento)
        _cbc(adquirente, "AdditionalAccountID", linea.cliente_tipo_documento.value)

        estado = _cac(fila, "Status")
        _cbc(estado, "ConditionCode", linea.estado.value)

        _sac(fila, "TotalAmount", importe(linea.importe_total), currencyID=MONEDA_RESUMEN)

        for instruccion, campo in _TOTALES:
            valor = getattr(linea, campo)
            # Solo se informan los totales que existen; declarar ceros de más
            # agrega ruido y ninguna regla los pide.
            if valor <= 0:
                continue
            pago = _sac(fila, "BillingPayment")
            _cbc(pago, "PaidAmount", importe(valor), currencyID=MONEDA_RESUMEN)
            _cbc(pago, "InstructionID", instruccion)

        self._igv(fila, linea)

    def _igv(self, fila: ET.Element, linea: LineaResumen) -> None:
        tributo = cat.TRIBUTO_POR_AFECTACION[TipoAfectacionIGV.GRAVADO]
        total = _cac(fila, "TaxTotal")
        _cbc(total, "TaxAmount", importe(linea.total_igv), currencyID=MONEDA_RESUMEN)
        subtotal = _cac(total, "TaxSubtotal")
        _cbc(subtotal, "TaxAmount", importe(linea.total_igv), currencyID=MONEDA_RESUMEN)
        categoria = _cac(subtotal, "TaxCategory")
        # La tasa va antes del esquema: es el orden de TaxCategoryType en UBL.
        # Sin ella SUNAT rechaza el resumen con 2992.
        _cbc(categoria, "Percent", importe(linea.tasa_igv))
        esquema = _cac(categoria, "TaxScheme")
        _cbc(esquema, "ID", tributo.codigo)
        _cbc(esquema, "Name", tributo.nombre)
        _cbc(esquema, "TaxTypeCode", tributo.codigo_internacional)


def generar_resumen_xml(resumen: ResumenDiario) -> str:
    """Devuelve el XML del resumen diario, sin firmar."""
    raiz = ResumenBuilder().construir(resumen)
    ET.indent(raiz, space="  ")
    cuerpo = ET.tostring(raiz, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n{cuerpo}\n'


def totales_del_resumen(resumen: ResumenDiario) -> dict[str, Decimal]:
    """Suma de cada total, útil para conciliar contra la caja del día."""
    campos = ["importe_total", "total_igv"] + [campo for _, campo in _TOTALES]
    return {campo: resumen.total(campo) for campo in campos}


__all__ = [
    "CUSTOMIZATION_RESUMEN",
    "NS_RESUMEN",
    "NS_SAC",
    "UBL_VERSION_RESUMEN",
    "ResumenBuilder",
    "generar_resumen_xml",
    "totales_del_resumen",
]
