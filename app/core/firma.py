"""Firmar cosas con la llave privada de MINAT, si esta máquina la tiene.

Es lo que convierte la instalación del maestro en su centro de control: con
la llave privada presente, MINAT puede generar códigos de activación y
licencias desde la propia consola, sin línea de comandos.

La regla de oro no cambia: la llave privada vive SOLO en la máquina del
maestro, como un archivo que él pone -nunca dentro del .exe que se reparte-.
Una instalación de negocio no tiene ese archivo, así que no puede firmar
nada: no puede fabricarse un código de activación ni una licencia. Por eso
el panel maestro solo aparece donde la llave existe.
"""

from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core.config import settings


def _rutas_candidatas() -> list[Path]:
    """Dónde buscar la llave privada, en orden.

    Primero lo que diga el entorno; después los nombres por convención,
    relativos al directorio de trabajo (en el .exe eso es MINAT-datos; en
    desarrollo, la raíz del repo).
    """
    rutas = []
    if settings.MINAT_LLAVE_FIRMA:
        rutas.append(Path(settings.MINAT_LLAVE_FIRMA).expanduser())
    rutas.append(Path("secretos-licencias/clave-privada.pem"))
    rutas.append(Path("clave-privada.pem"))
    return rutas


def ruta_de_la_llave() -> Path | None:
    """La primera ruta de llave privada que exista, o None si no hay ninguna."""
    for ruta in _rutas_candidatas():
        if ruta.is_file():
            return ruta
    return None


def hay_llave() -> bool:
    """¿Esta máquina puede firmar? (o sea, ¿es la del maestro?)."""
    return ruta_de_la_llave() is not None


def llave_privada() -> Ed25519PrivateKey:
    """La llave de firma de MINAT, donde esté y aunque esté cifrada.

    Es el único sitio que la abre: la consola y los scripts de licencias,
    activaciones y actualizaciones pasan por acá. Antes cada script la
    buscaba en una ruta fija y sin frase, así que no se podía ni mover
    fuera de la carpeta sincronizada ni cifrar sin romperlos.
    """
    ruta = ruta_de_la_llave()
    if ruta is None:
        raise RuntimeError(
            "Esta instalación no tiene la llave de firma. Generar códigos y "
            "licencias es solo para la máquina del maestro."
        )
    frase = settings.MINAT_FRASE_FIRMA
    try:
        clave = serialization.load_pem_private_key(
            ruta.read_bytes(), password=frase.encode("utf-8") if frase else None
        )
    except TypeError as error:
        # cryptography distingue los dos desencuentros con TypeError.
        raise RuntimeError(
            "MINAT_FRASE_FIRMA está puesta, pero la llave de firma no está cifrada."
            if frase
            else "La llave de firma está cifrada: falta MINAT_FRASE_FIRMA."
        ) from error
    except ValueError as error:
        raise RuntimeError("MINAT_FRASE_FIRMA no abre la llave de firma.") from error
    if not isinstance(clave, Ed25519PrivateKey):
        raise RuntimeError("La llave de firma no es Ed25519.")
    return clave


def firmar(payload: bytes) -> str:
    """Firma bytes con la llave privada y devuelve la firma en base64url."""
    return base64.urlsafe_b64encode(llave_privada().sign(payload)).decode().rstrip("=")


__all__ = ["firmar", "hay_llave", "llave_privada", "ruta_de_la_llave"]
