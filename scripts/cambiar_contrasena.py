"""Le pone una contraseña nueva a una cuenta de la consola.

Para el día en que alguien, tú incluido, se olvida de la suya. MINAT no
guarda contraseñas, solo una huella de la que no se puede volver atrás, así
que "recuperarla" no existe: se reemplaza.

    python -m scripts.cambiar_contrasena tu@correo.pe

Va por acá y no por la web por lo mismo que `crear_usuario`: para usarlo hay
que tener acceso al servidor. La contraseña se escribe en la terminal sin
que se vea y nunca se pasa por argumento.

De paso destraba la cuenta si quedó bloqueada por intentos fallidos, y
cierra todas sus sesiones abiertas.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from sqlalchemy import select

from app.core.database import SesionLocal, registrar_modelos
from app.core.usuarios import MINIMO_CONTRASENA, ErrorDeUsuario, Usuario, cambiar_contrasena


def main() -> int:
    partes = argparse.ArgumentParser(description="Cambia la contraseña de una cuenta de MINAT")
    partes.add_argument("correo")
    opciones = partes.parse_args()

    registrar_modelos()
    sesion = SesionLocal()
    try:
        correo = opciones.correo.strip().lower()
        usuario = sesion.scalar(select(Usuario).where(Usuario.correo == correo))
        if usuario is None:
            print(f"No hay ninguna cuenta con el correo {correo}.")
            return 1

        print(f"Cuenta: {usuario.correo} · {usuario.nombre}")
        print(f"La contraseña necesita al menos {MINIMO_CONTRASENA} caracteres.\n")
        nueva = getpass.getpass("Contraseña nueva: ")
        if nueva != getpass.getpass("Otra vez: "):
            print("\nNo coinciden. No se cambió nada.")
            return 1

        usuario.intentos_fallidos = 0
        usuario.trabada_hasta = None
        cambiar_contrasena(sesion, usuario, nueva)
    except ErrorDeUsuario as error:
        print(f"\n{error}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado. No se cambió nada.")
        return 1
    finally:
        sesion.close()

    print(f"\nListo. Entra en /consola/ con {correo} y la contraseña nueva.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
