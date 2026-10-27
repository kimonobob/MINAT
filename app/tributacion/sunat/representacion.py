"""La representación impresa: lo que el cliente se lleva en el papel.

El comprobante electrónico es el XML firmado; el papel es solo su
representación. Pero esa representación tiene reglas propias, y dos de
ellas son las que se olvidan siempre.

Fuente: RS 113-2018/SUNAT, Anexo A (Anexo N.° 6 "Aspectos técnicos - SEE
Del contribuyente"), numerales 6.2 y 6.4.

**Valor resumen** (6.2). "El valor resumen es la cadena resumen en base 64,
el cual es el resultado de aplicar el algoritmo matemático (denominado
función hash) al formato XML que representa el comprobante de pago
electrónico [...]. Corresponde al valor del elemento <ds:DigestValue>."
Se imprime en la parte inferior y en negro.

**Código QR** (6.4). Simbología QR Code 2005 (ISO/IEC 18004:2006), nivel de
corrección Q, codificación UTF-8, y esta estructura exacta, con pipe como
separador:

    RUC | TIPO DE DOCUMENTO | SERIE | NUMERO | MTO TOTAL IGV |
    MTO TOTAL DEL COMPROBANTE | FECHA DE EMISION |
    TIPO DE DOCUMENTO ADQUIRENTE | NUMERO DE DOCUMENTO ADQUIRENTE |
    VALOR RESUMEN

"La información [...] debe consignarse con el mismo formato empleado en el
comprobante de pago electrónico", de ahí que los importes se escriban con
dos decimales y la fecha en ISO, como en el XML.
"""

from __future__ import annotations

import io
from datetime import date
from decimal import Decimal

import segno
from lxml import etree

from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat import xml_seguro

SEPARADOR = "|"

# Nivel Q y UTF-8 son del numeral 6.4.2; no son una preferencia estética.
CORRECCION_QR = "q"
CODIFICACION_QR = "utf-8"


class ErrorDeRepresentacion(Exception):
    """Falta un dato que el papel exige."""


def resumen_de_firma(xml_firmado: str | bytes) -> str:
    """El valor resumen: el ds:DigestValue del XML que se envió.

    Se lee del XML en vez de recalcularlo a propósito. El digest que vale
    es el que viajó firmado; recalcularlo aquí abriría la puerta a que el
    papel diga un resumen y el documento otro.
    """
    crudo = xml_firmado.encode("utf-8") if isinstance(xml_firmado, str) else xml_firmado
    try:
        documento = xml_seguro.leer(crudo)
    except etree.XMLSyntaxError as error:
        raise ErrorDeRepresentacion("El XML firmado no se puede leer") from error

    valor = documento.find(f".//{{{cat.NS_DS}}}DigestValue")
    if valor is None or not (valor.text or "").strip():
        raise ErrorDeRepresentacion("El XML no trae ds:DigestValue: ¿está firmado?")
    return valor.text.strip()


def cadena_qr(
    *,
    ruc_emisor: str,
    tipo_comprobante: str,
    serie: str,
    numero: int,
    total_igv: Decimal | str,
    importe_total: Decimal | str,
    fecha_emision: date,
    tipo_documento_cliente: str,
    numero_documento_cliente: str,
    valor_resumen: str,
) -> str:
    """Los diez campos del numeral 6.4.3, en su orden, unidos por pipe.

    Un campo que no exista va vacío, no se omite: el numeral 6.3.3 lo dice
    para el PDF417 y la cantidad de campos es parte de la estructura.

    Nota: la lista literal del QR termina en VALOR RESUMEN sin pipe final,
    mientras que la del PDF417 —en el mismo anexo— sí lo lleva. Aquí se
    sigue la del QR al pie de la letra.
    """
    campos = [
        ruc_emisor,
        tipo_comprobante,
        serie,
        f"{numero:08d}",
        f"{Decimal(total_igv):.2f}",
        f"{Decimal(importe_total):.2f}",
        fecha_emision.isoformat(),
        tipo_documento_cliente,
        numero_documento_cliente,
        valor_resumen,
    ]
    return SEPARADOR.join(campos)


def qr_svg(cadena: str, escala: int = 3, borde: int = 1) -> str:
    """El QR como SVG, listo para incrustar en el ticket.

    Se devuelve SVG y no PNG porque el papel térmico y la pantalla usan
    resoluciones distintas: el vector sale nítido en las dos sin generar
    una imagen por tamaño. `borde` es la zona de silencio, que el numeral
    6.4.4.c exige de al menos 1 mm.
    """
    codigo = segno.make(cadena, error=CORRECCION_QR, encoding=CODIFICACION_QR)
    bufer = io.BytesIO()
    # Sin clases CSS y con el color puesto en el propio trazo: el SVG
    # tiene que verse igual incrustado en el ticket, en el visor de la
    # ticketera del local o en un PDF, sin depender de ninguna hoja de
    # estilos ajena. El numeral 6.4.4.d pide impresión en negro.
    codigo.save(
        bufer,
        kind="svg",
        scale=escala,
        border=borde,
        xmldecl=False,
        svgclass=None,
        lineclass=None,
        dark="#000000",
    )
    return bufer.getvalue().decode("utf-8")


__all__ = [
    "CODIFICACION_QR",
    "CORRECCION_QR",
    "SEPARADOR",
    "ErrorDeRepresentacion",
    "cadena_qr",
    "qr_svg",
    "resumen_de_firma",
]
