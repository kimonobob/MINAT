"""Dónde quedan guardados el XML firmado y la constancia de SUNAT.

El XML **es** el comprobante y el CDR es la prueba de que SUNAT lo recibió.
Hay obligación de conservar los dos, así que esto no es un detalle de
implementación: es la parte del sistema que responde "muéstrame la boleta
que emitiste hace ocho meses".

Tres decisiones que están acá y no en otro sitio:

- **Cada negocio guarda en su propia carpeta**, por RUC. Nunca se mezclan.
- **El XML se guarda antes de enviarlo.** Si el envío se corta a media
  respuesta, el documento ya existe y se puede reintentar o entregar.
- **El respaldo nunca interrumpe la emisión.** Si la copia falla, se anota
  y se sigue: quedarse sin copia es malo, no poder cobrar es peor.

Vivía dentro de la capa de rutas, que no tenía por qué saber de discos.
"""

from __future__ import annotations

from pathlib import Path

from app.core.config import settings
from app.core.registro import obtener
from app.negocios.modelos import Negocio

registro = obtener("almacen")


def carpeta(cual: str) -> Path:
    """La carpeta de un tipo de archivo: "xml", "cdr" o "certificates"."""
    return Path(settings.MINAT_ALMACEN) / cual


def guardar_cdr(nombre: str, contenido: bytes, negocio: Negocio) -> Path:
    """Cada negocio guarda lo suyo en su propia carpeta."""
    return _escribir(carpeta("cdr") / negocio.ruc / nombre, contenido)


def guardar_xml(nombre: str, contenido: bytes, negocio: Negocio) -> Path:
    """El XML firmado, que es el comprobante propiamente dicho.

    Se guarda antes de enviarlo: si el envío se corta a media respuesta, el
    documento ya existe y se puede reintentar o entregar al cliente.
    """
    return _escribir(carpeta("xml") / negocio.ruc / nombre, contenido)


def _escribir(destino: Path, contenido: bytes) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(contenido)
    _respaldar(destino, contenido)
    return destino


def _respaldar(destino: Path, contenido: bytes) -> None:
    """Copia el archivo fuera del equipo del local, apenas se emite.

    El XML es el comprobante y el CDR la prueba de que SUNAT lo recibio; hay
    obligacion de conservarlos, y en un local eso vive en el disco de una
    computadora que puede quemarse. Con MINAT_RESPALDO_RUTA apuntando a una
    carpeta sincronizada, la copia sale sola y sin que nadie se acuerde.

    Nunca interrumpe la emision: si el respaldo falla -el disco de red no
    responde, la carpeta esta llena- se avisa y se sigue. Quedarse sin copia
    es malo; no poder cobrar es peor.
    """
    if not settings.MINAT_RESPALDO_RUTA:
        return
    try:
        copia = Path(settings.MINAT_RESPALDO_RUTA).expanduser() / destino
        copia.parent.mkdir(parents=True, exist_ok=True)
        copia.write_bytes(contenido)
    except OSError as error:  # pragma: no cover - depende del disco
        registro.warning("No se pudo respaldar %s: %s", destino, error)


__all__ = ["carpeta", "guardar_cdr", "guardar_xml"]
