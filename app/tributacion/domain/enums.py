from enum import Enum


class TipoComprobante(str, Enum):
    """Catálogo 01 SUNAT: tipos de comprobante (subconjunto inicial).

    Preparado para incorporar posteriormente la nota de débito (08) y otros
    códigos del catálogo.
    """

    FACTURA = "01"
    BOLETA = "03"
    NOTA_CREDITO = "07"


class TipoNotaCredito(str, Enum):
    """Catálogo 09 SUNAT: por qué se emite la nota de crédito.

    Un comprobante electrónico aceptado no se borra ni se corrige: se emite
    una nota de crédito que lo referencia y dice qué le pasó. El motivo no
    es decorativo —SUNAT valida que sea coherente con el documento— y en un
    restaurante el 99% de los casos es el 01: la operación no ocurrió.
    """

    ANULACION_OPERACION = "01"
    ANULACION_ERROR_RUC = "02"
    CORRECCION_DESCRIPCION = "03"
    DESCUENTO_GLOBAL = "04"
    DESCUENTO_POR_ITEM = "05"
    DEVOLUCION_TOTAL = "06"
    DEVOLUCION_POR_ITEM = "07"
    OTROS_CONCEPTOS = "10"


class Moneda(str, Enum):
    """Códigos ISO 4217 soportados inicialmente."""

    PEN = "PEN"
    USD = "USD"


class TipoDocumentoIdentidad(str, Enum):
    """Catálogo 06 SUNAT: tipos de documento de identidad (subconjunto inicial)."""

    NO_DOMICILIADO_SIN_RUC = "0"
    DNI = "1"
    CARNET_EXTRANJERIA = "4"
    RUC = "6"
    PASAPORTE = "7"


class TipoAfectacionIGV(str, Enum):
    """Catálogo 07 SUNAT: afectación al IGV (operaciones onerosas iniciales).

    La afectación es siempre explícita; nunca se deduce del porcentaje.
    La arquitectura permite agregar el resto de códigos del catálogo
    (gratuitas 01-08, IVAP, etc.) sin cambios estructurales.
    """

    GRAVADO = "10"
    EXONERADO = "20"
    INAFECTO = "30"
    EXPORTACION = "40"


class UnidadMedida(str, Enum):
    """Catálogo 51 SUNAT: unidades de medida (subconjunto inicial)."""

    NIU = "NIU"
    ZZ = "ZZ"
    KGM = "KGM"
    LTR = "LTR"


class TipoOperacion(str, Enum):
    """Catálogo 51 SUNAT: tipo de operación (cbc:ProfileID).

    Solo se incluye el código verificado en la guía oficial de la boleta
    (ejemplo 1.4.A). El resto del catálogo se irá agregando conforme se
    confirme cada código contra SUNAT; no se inventan valores.
    """

    VENTA_INTERNA = "0101"


class FormaPago(str, Enum):
    """Forma de pago de la factura (cac:PaymentTerms).

    Obligatoria en facturas desde el 01/09/2021 (RS 193-2020/SUNAT).

    Solo se implementa CONTADO. El crédito exige además declarar el saldo
    pendiente y una cuota por fecha de vencimiento, que MINAT todavía no
    modela; se agregará cuando exista el caso de uso real.
    """

    CONTADO = "Contado"
