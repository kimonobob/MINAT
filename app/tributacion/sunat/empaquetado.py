"""Empaquetado ZIP de los comprobantes, tal como lo pide SUNAT.

Del "Manual del programador" (SEE - Sistemas del Contribuyente):

- El nombre del ZIP y del XML coinciden salvo la extensión, y siguen el
  formato `RUC-TipoComprobante-Serie-Correlativo` (sección 1.2).
- La sección 1.3 menciona una carpeta "dummy" dentro del ZIP, pero el
  servicio real la rechaza con el error 0160. Ver la nota en empaquetar().
- La codificación del XML es ISO-8859-1 cuando el contenido lleva acentos
  o eñes (sección 1.4.c).
"""

from __future__ import annotations

import io
import zipfile

CODIFICACION_SUNAT = "ISO-8859-1"


class ErrorDeEmpaquetado(Exception):
    """El comprobante no se puede empaquetar tal como está."""


def nombre_zip(nombre_xml: str) -> str:
    """`...-B001-00000001.xml` -> `...-B001-00000001.zip`"""
    raiz, _, extension = nombre_xml.rpartition(".")
    if not raiz or extension.lower() != "xml":
        raise ErrorDeEmpaquetado(f"Se esperaba un nombre .xml, llegó {nombre_xml!r}")
    return f"{raiz}.zip"


def codificar(xml: str, codificacion: str = CODIFICACION_SUNAT) -> bytes:
    """Codifica el XML y ajusta la declaración para que coincida.

    Si la declaración dice UTF-8 pero los bytes van en ISO-8859-1, cualquier
    parser lee basura donde había tildes. Se reescribe la declaración para
    que documento y bytes digan lo mismo.
    """
    cuerpo = xml
    if cuerpo.lstrip().startswith("<?xml"):
        fin = cuerpo.index("?>") + 2
        cuerpo = f'<?xml version="1.0" encoding="{codificacion}" standalone="no"?>' + cuerpo[fin:]
    try:
        return cuerpo.encode(codificacion)
    except UnicodeEncodeError as error:
        caracter = cuerpo[error.start : error.end]
        raise ErrorDeEmpaquetado(
            f"El comprobante tiene el carácter {caracter!r}, que no existe en "
            f"{codificacion}. SUNAT pide esa codificación para textos en español; "
            "revisa la descripción del producto o el nombre del cliente."
        ) from error


def empaquetar(nombre_xml: str, xml: str, codificacion: str = CODIFICACION_SUNAT) -> bytes:
    """Devuelve los bytes del ZIP que espera `sendBill`."""
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w", zipfile.ZIP_DEFLATED) as paquete:
        # El ZIP lleva SOLO el XML.
        #
        # La sección 1.3 del manual describe además "una carpeta de nombre
        # dummy (vacío)". Enviada a beta, esa carpeta hace que SUNAT responda
        # 0160 "El archivo XML esta vacio - Validation File size error", tanto
        # si se declara como entrada de directorio como si va de archivo vacío.
        # Sin ella el servicio procesa el documento con normalidad. Verificado
        # contra e-beta.sunat.gob.pe.
        paquete.writestr(nombre_xml, codificar(xml, codificacion))
    return bufer.getvalue()


def reempaquetar(nombre_xml: str, xml_guardado: bytes) -> bytes:
    """El ZIP de un XML que ya está firmado y guardado, sin tocarle un byte.

    Es lo que usa el reintento. Volver a codificar el texto podría cambiar
    algún octeto —la declaración, un salto de línea— y la firma cubre esos
    octetos y no otros: lo que se reenvía tiene que ser lo que se guardó.
    """
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w", zipfile.ZIP_DEFLATED) as paquete:
        paquete.writestr(nombre_xml, xml_guardado)
    return bufer.getvalue()


def extraer_xml(contenido_zip: bytes) -> tuple[str, bytes]:
    """Saca el primer XML de un ZIP. Sirve para leer el CDR que responde SUNAT.

    Devuelve el nombre del archivo y sus bytes crudos; interpretarlo es
    trabajo del Hito 6.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(contenido_zip)) as paquete:
            nombres = [nombre for nombre in paquete.namelist() if nombre.lower().endswith(".xml")]
            if not nombres:
                raise ErrorDeEmpaquetado(f"El ZIP no contiene ningún XML: {paquete.namelist()}")
            return nombres[0], paquete.read(nombres[0])
    except zipfile.BadZipFile as error:
        raise ErrorDeEmpaquetado("La respuesta de SUNAT no es un ZIP válido") from error


__all__ = [
    "CODIFICACION_SUNAT",
    "ErrorDeEmpaquetado",
    "codificar",
    "empaquetar",
    "extraer_xml",
    "nombre_zip",
    "reempaquetar",
]
