"""Deja la carpeta de respaldo solo para quienes deben entrar.

    python -m scripts.proteger_respaldo              # muestra quién más puede entrar
    python -m scripts.proteger_respaldo --aplicar    # y lo cierra

Quienes deben: el dueño de la carpeta, quien corre MINAT, el sistema y los
administradores. El espejo de XML y CDR va sin cifrar a propósito (son los
comprobantes, que hay que poder leer sin MINAT), así que lo que lo protege es
esto. En OneDrive, además, la cuenta: con segundo factor y sin compartir la
carpeta.

Para deshacerlo (volver a heredar los permisos de la carpeta de arriba):
    icacls "<carpeta>" /inheritance:e
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.core import respaldo
from app.core.config import settings


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    lector.add_argument("--carpeta", type=Path, help="por defecto, MINAT_RESPALDO_RUTA")
    lector.add_argument("--aplicar", action="store_true", help="cerrar los permisos")
    args = lector.parse_args(argumentos)

    carpeta = args.carpeta or (
        Path(settings.MINAT_RESPALDO_RUTA).expanduser() if settings.MINAT_RESPALDO_RUTA else None
    )
    if carpeta is None or not carpeta.is_dir():
        print("No hay carpeta de respaldo: configura MINAT_RESPALDO_RUTA o pasa --carpeta.")
        return 2

    otros = respaldo.permisos_abiertos(carpeta)
    if not otros:
        print(f"{carpeta}: solo entran el dueño, MINAT, el sistema y los administradores.")
        return 0
    print(f"{carpeta}: además de los que deben, pueden entrar:")
    for nombre in otros:
        print(f"  - {nombre}")
    if not args.aplicar:
        print("\nPara cerrarlo: python -m scripts.proteger_respaldo --aplicar")
        return 1

    respaldo.cerrar_permisos(carpeta)
    quedan = respaldo.permisos_abiertos(carpeta)
    if quedan:
        print(f"\nNo se pudo cerrar del todo; siguen: {', '.join(quedan)}")
        return 1
    print("\nListo: ahora solo entran el dueño, MINAT, el sistema y los administradores.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
