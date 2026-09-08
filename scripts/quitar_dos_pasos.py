"""Apaga el segundo factor de una cuenta, desde el servidor.

Es la salida para el día real: el teléfono se perdió, se robó o se murió, y
su dueño ya no puede generar códigos. Desde la web esto no se puede hacer a
propósito —apagarlo ahí exige justamente un código vigente— porque una
puerta de emergencia alcanzable por internet es una puerta, a secas.

Esto en cambio exige lo que un atacante remoto no tiene: estar dentro de la
máquina. Quien puede correr este guion puede de todos modos abrir la base.

    python -m scripts.quitar_dos_pasos correo@ejemplo.pe

Además de apagarlo cierra todas las sesiones de la cuenta: si el teléfono
se lo llevó alguien, lo que hubiera abierto se corta acá.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from app.core.database import SesionLocal, registrar_modelos
from app.core.usuarios import Usuario, quitar_dos_pasos


def main() -> int:
    partes = argparse.ArgumentParser(description="Apaga el 2FA de una cuenta (emergencia)")
    partes.add_argument("correo")
    opciones = partes.parse_args()

    registrar_modelos()
    sesion = SesionLocal()
    try:
        usuario = sesion.scalar(
            select(Usuario).where(Usuario.correo == opciones.correo.strip().lower())
        )
        if usuario is None:
            print(f"No hay ninguna cuenta con el correo {opciones.correo}.")
            return 1
        if not usuario.totp_activo:
            print(f"{usuario.correo} no tiene el segundo factor activo. Nada que hacer.")
            return 0

        quitar_dos_pasos(sesion, usuario)
    finally:
        sesion.close()

    print(f"Listo: {opciones.correo} entra otra vez solo con su contraseña.")
    print("Todas sus sesiones quedaron cerradas. Que lo reactive con el teléfono nuevo.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
