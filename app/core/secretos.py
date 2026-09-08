"""Los secretos de los negocios, cifrados en reposo.

Mientras MINAT corría en la máquina de cada local esto no hacía falta: la
contraseña del certificado estaba en la misma computadora que el
certificado, y quien tuviera una tenía la otra.

Alojando los certificados de varios negocios en un servidor, eso cambia por
completo. La base y la carpeta de certificados dejan de ser "los datos de un
local" y pasan a ser **la capacidad de firmar a nombre de veinte
contribuyentes**. Un respaldo que se filtra, un disco que se vende sin
borrar o una copia de la base en un correo dejarían de ser un incidente de
privacidad para convertirse en que alguien puede emitir comprobantes a
nombre de tus clientes.

La defensa es simple y vieja: lo que abre los secretos **no vive con los
secretos**. La llave maestra va en el entorno del servidor —una variable,
un gestor de secretos, nunca la base— y sin ella la base cifrada no sirve
de nada.

Lo que esto **no** resuelve, para que nadie se confíe de más: mientras el
servicio corre, el proceso tiene la llave en memoria y puede descifrar
todo. Esto protege el reposo —respaldos, discos, volcados de base—, no a
alguien dentro del servidor en marcha.
"""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

# Marca al principio del texto cifrado. Sirve para distinguir lo que ya está
# cifrado de lo que quedó de antes en claro, y así poder migrar sin
# adivinar ni romper una base a medio convertir.
MARCA = "enc:v1:"


class ErrorDeSecreto(Exception):
    """No hay llave maestra, o el dato cifrado no abre con la que hay."""


def hay_llave() -> bool:
    return bool(settings.MINAT_LLAVE_MAESTRA)


def _fernet() -> Fernet:
    """La llave maestra, en la forma que espera Fernet.

    Se admite una llave Fernet de verdad (44 caracteres en base64) y también
    una frase cualquiera, que se deriva con SHA-256. Lo segundo es peor
    —una frase corta es adivinable— pero es lo que alguien va a poner el
    primer día, y negarse a arrancar por eso solo consigue que se deje todo
    en claro.
    """
    cruda = settings.MINAT_LLAVE_MAESTRA
    if not cruda:
        raise ErrorDeSecreto(
            "Falta MINAT_LLAVE_MAESTRA. Sin ella no se pueden leer los secretos "
            "cifrados. Genera una con: python -m scripts.llave_maestra"
        )
    try:
        return Fernet(cruda.encode("utf-8"))
    except (ValueError, TypeError):
        derivada = base64.urlsafe_b64encode(hashlib.sha256(cruda.encode("utf-8")).digest())
        return Fernet(derivada)


def cifrar(valor: str | None) -> str | None:
    """Cifra un secreto. Sin llave maestra lo deja como está.

    Que pase en claro cuando no hay llave es deliberado: MINAT tiene que
    poder correr en la máquina de un local sin configurar nada. Quien
    centraliza configura la llave, y ahí sí se cifra.
    """
    if valor is None or valor == "":
        return valor
    if esta_cifrado(valor) or not hay_llave():
        return valor
    return MARCA + _fernet().encrypt(valor.encode("utf-8")).decode("ascii")


def descifrar(valor: str | None) -> str | None:
    """Abre un secreto. Lo que no está cifrado se devuelve tal cual."""
    if valor is None or valor == "":
        return valor
    if not esta_cifrado(valor):
        return valor
    try:
        return _fernet().decrypt(valor[len(MARCA) :].encode("ascii")).decode("utf-8")
    except InvalidToken as error:
        raise ErrorDeSecreto(
            "El secreto no abre con la llave maestra actual. Si cambiaste "
            "MINAT_LLAVE_MAESTRA, los datos cifrados con la anterior no se "
            "recuperan: hay que volver a cargarlos."
        ) from error


def esta_cifrado(valor: str | None) -> bool:
    return bool(valor) and valor.startswith(MARCA)


def generar_llave_maestra() -> str:
    """Una llave nueva, para poner en el entorno del servidor."""
    return Fernet.generate_key().decode("ascii")


__all__ = [
    "MARCA",
    "ErrorDeSecreto",
    "cifrar",
    "descifrar",
    "esta_cifrado",
    "generar_llave_maestra",
    "hay_llave",
]
