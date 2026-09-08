"""Crea el par de llaves con el que se firman y verifican las licencias.

Se corre UNA vez. Deja la clave privada en `secretos-licencias/` (ignorada
por git, jamás va al repo ni al .exe) e imprime la clave pública, que es la
que se pega en `app/core/licencia.py` (constante `CLAVE_PUBLICA_B64`).

Ojo: si regeneras el par, TODAS las licencias ya emitidas dejan de valer,
porque se firmaron con la privada anterior. Solo se hace al empezar, o si
crees que la privada se filtró.
"""

from __future__ import annotations

import base64
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

CARPETA = Path("secretos-licencias")
CLAVE_PRIVADA = CARPETA / "clave-privada.pem"


def main() -> None:
    if CLAVE_PRIVADA.exists():
        print(f"Ya existe {CLAVE_PRIVADA}. No se regenera para no invalidar licencias.")
        privada = serialization.load_pem_private_key(CLAVE_PRIVADA.read_bytes(), password=None)
    else:
        CARPETA.mkdir(exist_ok=True)
        privada = Ed25519PrivateKey.generate()
        CLAVE_PRIVADA.write_bytes(
            privada.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption(),
            )
        )
        print(f"Clave privada creada en {CLAVE_PRIVADA} (guárdala bien, no la compartas).")

    publica = privada.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    print()
    print("Pega esto en app/core/licencia.py, en CLAVE_PUBLICA_B64:")
    print()
    print(f'    CLAVE_PUBLICA_B64 = "{base64.b64encode(publica).decode()}"')
    print()


if __name__ == "__main__":
    main()
