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

import os
from pathlib import Path

from app.core import respaldo
from app.core.config import settings
from app.core.registro import obtener
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import ahora_peru_naive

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

    Y nunca pisa una copia distinta: un comprobante se escribe una sola vez,
    así que si el respaldo ya tiene otro archivo con ese nombre, alguno de
    los dos es el bueno y no le toca a esta copia decidir cuál. El que había
    se aparta con `.anterior-<fecha>` al lado. Así se perdieron las copias
    de B001-1 y B001-2, cuando las pruebas escribían en la carpeta real.
    """
    if not settings.MINAT_RESPALDO_RUTA:
        return
    try:
        copia = respaldo.ruta_en_espejo(destino)
        if copia.exists():
            if copia.read_bytes() == contenido:
                return
            marca = f"{ahora_peru_naive():%Y%m%d-%H%M%S}"
            apartada = copia.with_name(f"{copia.name}.anterior-{marca}")
            os.replace(copia, apartada)
            registro.warning("El respaldo tenía otro %s: quedó como %s", copia.name, apartada.name)
        respaldo.escribir_atomico(copia, contenido)
    except OSError as error:  # pragma: no cover - depende del disco
        registro.warning("No se pudo respaldar %s: %s", destino, error)


__all__ = ["carpeta", "guardar_cdr", "guardar_xml"]
