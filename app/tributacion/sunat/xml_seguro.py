"""Leer XML que llega de afuera sin que el XML decida qué más se lee.

Un XML puede declarar entidades: `<!ENTITY x SYSTEM "file:///...">` hace
que el lector abra un archivo del disco y lo meta en el documento (XXE), y
diez entidades anidadas convierten mil bytes en mil millones (la "risa de
mil millones"). Lo que responde SUNAT pasa por la red, y la representación
impresa lee archivos del disco: ninguno de los dos debería poder hacer eso.

Con la lxml que hoy trae MINAT (6.x) los dos ataques ya fallan con el lector
por defecto; se comprobó contra un archivo de prueba en la auditoría de
MINAT 1.0. Pero `requirements.txt` acepta `lxml>=5.0`, y esa protección
depende de la versión que toque instalar. Acá se pide explícitamente, para
que no dependa de eso.

La firma (`firma.py`) no pasa por acá a propósito: lee el XML que MINAT
mismo acaba de generar, y tocar cómo se lee lo que se firma pide pruebas de
regresión de la firma, no un cambio de pasada.
"""

from __future__ import annotations

from lxml import etree


def _lector() -> etree.XMLParser:
    # Uno por llamada: un XMLParser de lxml no se debe compartir entre hilos
    # que lean a la vez, y armarlo cuesta menos que leer un CDR.
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
    )


def leer(datos: bytes) -> etree._Element:
    """Interpreta el XML sin resolver entidades ni ir a la red.

    Levanta `etree.XMLSyntaxError` igual que `etree.fromstring`, así que
    quien ya lo atrapaba no cambia.
    """
    return etree.fromstring(datos, parser=_lector())


__all__ = ["leer"]
