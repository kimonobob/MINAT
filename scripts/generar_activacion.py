"""Genera el código que activa una instalación y crea TU cuenta maestra.

SOLO para ti: usa la clave privada de MINAT. Con este código, una
instalación fresca deja de estar bloqueada y crea tu cuenta de maestro. Los
negocios no pueden generarlo -no tienen la clave-, así que nunca se hacen
dueños de MINAT: reciben de ti una cuenta limitada, creada desde adentro.

El código lleva el HASH de la contraseña, no la contraseña. Aunque alguien
lo vea, no saca tu clave.

Uso:
    python -m scripts.generar_activacion --correo yddesomar@gmail.com \
        --nombre "Eddy" --clave "una-frase-larga-y-secreta"

Pégalo en la instalación nueva, en la pantalla de activación. Después entras
con ese correo y esa contraseña, y creas las cuentas de los negocios.
"""

from __future__ import annotations

import argparse
import base64
import json
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from app.core.usuarios import Rol, cifrar_contrasena, revisar_contrasena

CLAVE_PRIVADA = Path("secretos-licencias/clave-privada.pem")


def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def generar(correo: str, nombre: str, clave: str, rol: str = Rol.DUENO.value) -> str:
    if not CLAVE_PRIVADA.exists():
        raise SystemExit(
            f"No encuentro la clave privada en {CLAVE_PRIVADA}. "
            "Créala con: python -m scripts.generar_llave_licencias"
        )
    revisar_contrasena(clave)  # el mínimo de siempre, para no crear una débil
    privada = serialization.load_pem_private_key(CLAVE_PRIVADA.read_bytes(), password=None)
    cuenta = {
        "correo": correo.strip(),
        "nombre": nombre.strip(),
        "hash": cifrar_contrasena(clave),
        "rol": rol,
    }
    carga = json.dumps(cuenta, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return f"MINATACT1.{_b64(carga)}.{_b64(privada.sign(carga))}"


def main() -> None:
    p = argparse.ArgumentParser(description="Genera un código de activación de MINAT.")
    p.add_argument("--correo", required=True, help="Correo de la cuenta maestra")
    p.add_argument("--nombre", default="Administrador", help="Nombre de la persona")
    p.add_argument("--clave", required=True, help="Contraseña que usarás para entrar")
    args = p.parse_args()

    token = generar(args.correo, args.nombre, args.clave)
    print()
    print(f"  Código de activación para {args.correo}")
    print("  Pégalo en la pantalla de activación de la instalación nueva:")
    print()
    print(token)
    print()
    print("  Luego entra con ese correo y la contraseña que elegiste.")
    print()


if __name__ == "__main__":
    main()
