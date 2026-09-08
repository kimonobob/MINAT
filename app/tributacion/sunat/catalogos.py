"""Constantes SUNAT para UBL 2.1.

Todo lo que hay aquí está transcrito de la "Guía de Elaboración de Documentos
XML - Boleta Electrónica UBL 2.1" (SUNAT, versión 1.0, mayo 2017) y del
Anexo N.° 8 "Catálogo de códigos". No se inventa ningún código: si algo no
está verificado, se marca explícitamente.
"""

from app.tributacion.domain.enums import TipoAfectacionIGV

# --- Espacios de nombres del elemento raíz Invoice -------------------------

NS_INVOICE = "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2"
# La nota de crédito no es una factura con signo cambiado: es otro documento
# UBL, con su propio esquema y su propia raíz.
NS_CREDIT_NOTE = "urn:oasis:names:specification:ubl:schema:xsd:CreditNote-2"
NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"
NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
NS_EXT = "urn:oasis:names:specification:ubl:schema:xsd:CommonExtensionComponents-2"
NS_DS = "http://www.w3.org/2000/09/xmldsig#"

# Declarados en la raíz igual que en el ejemplo oficial de SUNAT. El de ds
# se usa recién al firmar (Hito 4); el resto no se usa nunca, pero el
# ejemplo los declara y se respeta.
NS_DECORATIVOS = {
    "xmlns:ccts": "urn:un:unece:uncefact:documentation:2",
    "xmlns:ds": NS_DS,
    "xmlns:qdt": "urn:oasis:names:specification:ubl:schema:xsd:QualifiedDatatypes-2",
    "xmlns:udt": ("urn:un:unece:uncefact:data:specification:UnqualifiedDataTypesSchemaModule:2"),
    "xmlns:xsi": "http://www.w3.org/2001/XMLSchema-instance",
}

# --- Versiones -------------------------------------------------------------

UBL_VERSION_ID = "2.1"
CUSTOMIZATION_ID = "2.0"

# --- URIs de catálogo ------------------------------------------------------

_BASE_CATALOGO = "urn:pe:gob:sunat:cpe:see:gem:catalogos"
URI_CATALOGO_01 = f"{_BASE_CATALOGO}:catalogo01"  # tipo de documento
URI_CATALOGO_06 = f"{_BASE_CATALOGO}:catalogo06"  # documento de identidad
URI_CATALOGO_07 = f"{_BASE_CATALOGO}:catalogo07"  # afectación IGV
URI_CATALOGO_16 = f"{_BASE_CATALOGO}:catalogo16"  # tipo de precio
URI_CATALOGO_53 = f"{_BASE_CATALOGO}:catalogo53"  # motivo de cargo/descuento
# La guía usa "catalogo17" en el schemeURI de cbc:ProfileID aunque el dato
# pertenezca al catálogo 51 (tipo de operación). Se respeta el literal oficial.
URI_CATALOGO_TIPO_OPERACION = f"{_BASE_CATALOGO}:catalogo17"
URI_CATALOGO_09 = f"{_BASE_CATALOGO}:catalogo09"

# --- Nombres de lista ------------------------------------------------------

AGENCIA_SUNAT = "PE:SUNAT"
AGENCIA_UNECE = "United Nations Economic Commission for Europe"

# Valores tomados de las reglas 4252/4255/4256. Los textos largos que usa
# el ejemplo de 2017 ("SUNAT:Identificador de...") generan observaciones.
LISTA_TIPO_DOCUMENTO = "Tipo de Documento"
LISTA_TIPO_NOTA_CREDITO = "Tipo de Nota de Credito"
LISTA_TIPO_OPERACION = "SUNAT:Identificador de Tipo de Operación"
LISTA_DOCUMENTO_IDENTIDAD = "Documento de Identidad"
LISTA_AFECTACION_IGV = "Afectacion del IGV"
LISTA_TIPO_PRECIO = "Tipo de Precio"
LISTA_CARGO_DESCUENTO = "Cargo/descuento"

ESQUEMA_CATEGORIA_IMPUESTO = "UN/ECE 5305"
ESQUEMA_TRIBUTO = "UN/ECE 5153"
NOMBRE_CATEGORIA_IMPUESTO = "Tax Category Identifier"
NOMBRE_ESQUEMA_TRIBUTO = "Codigo de tributos"

UNIDAD_LISTA = "UN/ECE rec 20"
MONEDA_LISTA_ID = "ISO 4217 Alpha"
MONEDA_LISTA_NOMBRE = "Currency"

# La moneda a la que se convierte siempre: el tributo se determina en soles
# aunque se haya cobrado en otra cosa.
MONEDA_NACIONAL = "PEN"

# --- Catálogo 52: leyendas -------------------------------------------------

LEYENDA_MONTO_EN_LETRAS = "1000"

# --- Catálogo 53: motivo de cargo/descuento -------------------------------

# Las reglas de validación de SUNAT (30.07.2026) fijan el significado:
#   '00' descuento que SÍ afecta la base imponible del ítem
#   '01' descuento que NO afecta la base imponible
# El descuento de MINAT rebaja el valor de venta, así que es '00'. Esto
# importa: cbc:AllowanceTotalAmount suma únicamente los descuentos '01' y
# los globales '03', nunca los '00'.
DESCUENTO_AFECTA_BASE = "00"

# --- Catálogo 16: tipo de precio ------------------------------------------

PRECIO_UNITARIO_CON_IGV = "01"  # precio de venta unitario (operación onerosa)
VALOR_REFERENCIAL_GRATUITO = "02"  # reservado: operaciones no onerosas


class TributoUBL:
    """Datos del tributo que exige cac:TaxCategory para una afectación."""

    __slots__ = ("categoria", "codigo", "codigo_internacional", "nombre")

    def __init__(self, categoria: str, codigo: str, nombre: str, codigo_internacional: str) -> None:
        self.categoria = categoria
        self.codigo = codigo
        self.nombre = nombre
        self.codigo_internacional = codigo_internacional


# Catálogo 05 (Anexo N.° 8) para el código/nombre/código internacional.
# La letra de categoría (UN/ECE 5305) está confirmada en la guía oficial
# únicamente para GRAVADO ("S"); E/O/G provienen de la semántica UN/ECE 5305 y
# del uso estándar en el mercado peruano, y quedan pendientes de confirmar
# contra SUNAT beta antes de emitir en producción.
TRIBUTO_POR_AFECTACION = {
    TipoAfectacionIGV.GRAVADO: TributoUBL("S", "1000", "IGV", "VAT"),
    TipoAfectacionIGV.EXONERADO: TributoUBL("E", "9997", "EXO", "VAT"),
    TipoAfectacionIGV.INAFECTO: TributoUBL("O", "9998", "INA", "FRE"),
    TipoAfectacionIGV.EXPORTACION: TributoUBL("G", "9995", "EXP", "FRE"),
}
