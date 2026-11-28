"""Crea una cuenta para entrar a la consola.

Va por acá y no por la web a propósito. Un formulario de registro abierto
«solo hasta que exista el primer usuario» es una puerta que alguien
encuentra antes que tú: basta con llegar antes. Desde el servidor, en
cambio, ya hay que tener acceso al servidor.

    python -m scripts.crear_usuario

O sin preguntas, para el guion de instalación:

    python -m scripts.crear_usuario --correo tu@correo.pe --nombre "Eddy" --rol dueno

La contraseña no se pasa por argumento nunca: quedaría en el historial de la
terminal y en la lista de procesos de la máquina.
"""

from __future__ import annotations

import argparse
import getpass
import sys

from app.core.database import SesionLocal, registrar_modelos
from app.core.usuarios import (
    MINIMO_CONTRASENA,
    ErrorDeUsuario,
    Rol,
    crear_usuario,
    hay_usuarios,
)


def main() -> int:
    partes = argparse.ArgumentParser(description="Crea una cuenta de la consola de MINAT")
    partes.add_argument("--correo")
    partes.add_argument("--nombre")
    partes.add_argument(
        "--rol",
        choices=[r.value for r in Rol],
        help="dueno: todo · operador: ver y atender · contador: solo mirar",
    )
    opciones = partes.parse_args()

    registrar_modelos()
    sesion = SesionLocal()
    try:
        primera = not hay_usuarios(sesion)
        if primera:
            print("No hay ninguna cuenta todavía: esta será la del dueño.\n")

        correo = opciones.correo or input("Correo: ").strip()
        nombre = opciones.nombre or input("Nombre de la persona: ").strip()

        # La primera cuenta es del dueño sí o sí: si fuera de operador, no
        # habría quién pueda crear las demás.
        rol = Rol.DUENO if primera else Rol(opciones.rol or Rol.OPERADOR.value)
        if not primera and opciones.rol is None:
            print(f"\nRoles: {', '.join(r.value for r in Rol)}")
            elegido = input(f"Rol [{Rol.OPERADOR.value}]: ").strip()
            rol = Rol(elegido) if elegido else Rol.OPERADOR

        print(
            f"\nLa contraseña necesita al menos {MINIMO_CONTRASENA} caracteres."
            "\nUna frase de tres o cuatro palabras es más segura que 'Negocio2026!'"
            " y más fácil de recordar.\n"
        )
        contrasena = getpass.getpass("Contraseña: ")
        if contrasena != getpass.getpass("Otra vez: "):
            print("\nNo coinciden. No se creó nada.")
            return 1

        usuario = crear_usuario(
            sesion, correo=correo, nombre=nombre, contrasena=contrasena, rol=rol
        )
    except ErrorDeUsuario as error:
        print(f"\n{error}")
        return 1
    except (KeyboardInterrupt, EOFError):
        print("\nCancelado. No se creó nada.")
        return 1
    finally:
        sesion.close()

    print(f"\nListo: {usuario.correo} · {usuario.papel.etiqueta}")
    print("Entra en /consola/ con ese correo y esa contraseña.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
