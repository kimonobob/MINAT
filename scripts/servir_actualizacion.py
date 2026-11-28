"""Empaqueta una actualización y la SIRVE desde tu PC, para probar sin GitHub.

Es el atajo para tu loop de desarrollo: en vez de desinstalar y reinstalar
en el equipo de prueba, publicas una versión nueva acá y ese equipo la baja
solo (le sale el banner "Actualizar").

Cómo se usa, en dos máquinas de la misma red (o por Tailscale):

  EN TU PC (la de desarrollo):
    python -m scripts.servir_actualizacion --version 0.4.0
    # solo la interfaz (rápido). Para actualizar también el programa:
    python -m scripts.servir_actualizacion --version 0.4.0 --con-motor

  EN EL EQUIPO DE PRUEBA (una sola vez):
    pon en su MINAT-datos\\.env la línea que este script te imprime, p. ej.
    MINAT_ACTUALIZACION_URL=http://192.168.1.36:9000
    y reinicia MINAT. Desde ahí, cada vez que publiques, le saldrá el banner.

Ojo: sube el --version cada vez (0.4.0 -> 0.4.1 -> ...); así MINAT sabe que
hay algo más nuevo. Para actualizar el PROGRAMA (--con-motor) primero
recompila el .exe con `python -m despliegue.construir_escritorio`.
"""

from __future__ import annotations

import argparse
import functools
import subprocess
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app.core.config import settings
from app.core.red import ip_de_la_red

RAIZ = Path(__file__).resolve().parent.parent


def _interfaz_por_defecto() -> str:
    for c in (settings.MINAT_POS_RUTA, str(RAIZ.parent / "chifaa")):
        if c and Path(c).expanduser().is_dir():
            return str(Path(c).expanduser())
    raise SystemExit("No encuentro la carpeta de la interfaz. Pásala con --interfaz.")


def main() -> None:
    p = argparse.ArgumentParser(description="Empaqueta y sirve una actualización de MINAT.")
    p.add_argument("--version", required=True, help="Versión nueva (súbela cada vez)")
    p.add_argument("--interfaz", default=None, help="Carpeta de interfaz (def. el negocio)")
    p.add_argument("--con-motor", action="store_true", help="Incluir también el programa")
    p.add_argument("--notas", default="Mejoras y correcciones", help="Qué cambió")
    p.add_argument("--puerto", type=int, default=9000, help="Puerto donde servir (def. 9000)")
    args = p.parse_args()

    # 1. Empaquetar y firmar, reusando el publicador.
    orden = [
        sys.executable,
        "-m",
        "scripts.publicar_actualizacion",
        "--version",
        args.version,
        "--interfaz",
        args.interfaz or _interfaz_por_defecto(),
        "--notas",
        args.notas,
    ]
    if args.con_motor:
        exe = RAIZ / "dist" / "MINAT.exe"
        if not exe.is_file():
            raise SystemExit("No hay dist/MINAT.exe. Recompílalo antes con construir_escritorio.")
        orden += ["--motor", str(exe)]
    if subprocess.run(orden, cwd=RAIZ).returncode != 0:
        raise SystemExit("Falló el empaquetado.")

    carpeta = RAIZ / f"release-{args.version}"
    ip = ip_de_la_red() or "127.0.0.1"

    print()
    print("=" * 60)
    print("  Sirviendo la actualización. Deja esta ventana abierta.")
    print()
    print("  En el equipo de prueba, en su MINAT-datos\\.env pon:")
    print(f"    MINAT_ACTUALIZACION_URL=http://{ip}:{args.puerto}")
    print("  (una sola vez; luego reinicia MINAT). Ctrl+C para parar.")
    print("=" * 60)
    print()

    manejador = functools.partial(SimpleHTTPRequestHandler, directory=str(carpeta))
    servidor = ThreadingHTTPServer(("0.0.0.0", args.puerto), manejador)  # nosec B104 - desarrollo; paquetes firmados
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nDetenido.")


if __name__ == "__main__":
    main()
