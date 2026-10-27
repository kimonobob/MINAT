"""Escribe requirements-lock.txt: las versiones exactas con que se probó MINAT.

`requirements.txt` dice lo mínimo que MINAT necesita (`fastapi>=0.115`).
Eso está bien para desarrollar, pero dos instalaciones del mismo día pueden
terminar con versiones distintas, y entonces "pasaron las pruebas" deja de
decir algo sobre la máquina del local. El lock dice exactamente qué versión
de cada paquete estaba instalada cuando pasó la suite.

    python -m scripts.congelar_dependencias

No es un `pip freeze`: recorre el árbol de dependencias desde
`requirements-dev.txt`, así que lo que alguien instaló a mano en el entorno
y MINAT no usa (un lector de PDF, por ejemplo) no se cuela en el lock.

Para instalar exactamente lo probado:

    pip install -r requirements-lock.txt
"""

from __future__ import annotations

import sys
from importlib import metadata
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

RAIZ = Path(__file__).resolve().parent.parent
DESTINO = RAIZ / "requirements-lock.txt"


def _raices(archivo: Path) -> list[Requirement]:
    """Los requisitos de un archivo, siguiendo sus `-r`."""
    raices = []
    for linea in archivo.read_text(encoding="utf-8").splitlines():
        linea = linea.split("#", 1)[0].strip()
        if not linea:
            continue
        if linea.startswith("-r"):
            raices += _raices(archivo.parent / linea[2:].strip())
            continue
        raices.append(Requirement(linea))
    return raices


def _cierre(raices: list[Requirement]) -> dict[str, str]:
    """Nombre -> versión instalada, de las raíces y todo lo que arrastran."""
    entorno = default_environment()
    instalados: dict[str, str] = {}
    pendientes = [(r, frozenset(r.extras)) for r in raices]
    while pendientes:
        requisito, extras = pendientes.pop()
        nombre = canonicalize_name(requisito.name)
        try:
            distribucion = metadata.distribution(requisito.name)
        except metadata.PackageNotFoundError:
            print(f"Falta instalar {requisito.name}: no se puede fijar su versión.")
            sys.exit(1)
        primera_vez = nombre not in instalados
        instalados[nombre] = distribucion.version
        if not primera_vez and not extras:
            continue
        for texto in distribucion.requires or []:
            hijo = Requirement(texto)
            # Un marcador `extra == "..."` solo vale si se pidió ese extra.
            if hijo.marker is not None and not any(
                hijo.marker.evaluate({**entorno, "extra": extra}) for extra in extras or {""}
            ):
                continue
            pendientes.append((hijo, frozenset(hijo.extras)))
    return instalados


def main() -> int:
    versiones = _cierre(_raices(RAIZ / "requirements-dev.txt"))
    python = ".".join(str(n) for n in sys.version_info[:3])
    lineas = [
        "# Versiones exactas con que pasó la suite de MINAT.",
        f"# Python {python}. Generado por: python -m scripts.congelar_dependencias",
        "# No editar a mano: se regenera después de actualizar algo y volver a probar.",
        "",
        *(f"{nombre}=={versiones[nombre]}" for nombre in sorted(versiones)),
        "",
    ]
    DESTINO.write_text("\n".join(lineas), encoding="utf-8")
    print(f"{DESTINO.name}: {len(versiones)} paquetes fijados")
    return 0


if __name__ == "__main__":
    sys.exit(main())
