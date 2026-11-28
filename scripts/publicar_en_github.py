"""Publica una actualización en GitHub Releases. Un comando y listo.

Hace las dos mitades de golpe: empaqueta y FIRMA la versión (lo mismo que
`publicar_actualizacion`) y después la sube como release, para no tener que
arrastrar tres archivos a la web cada vez.

GitHub es la fuente buena para locales de verdad: está siempre disponible,
así que no depende de que tu PC esté prendida ni de estar en la misma red.

Uso:
    python -m scripts.publicar_en_github --version 0.4.5 --notas "Qué cambió"
    python -m scripts.publicar_en_github --version 0.4.5 --sin-motor

Antes, una sola vez:
    gh auth login          (para que GitHub sepa quién eres)

Que el repositorio sea PÚBLICO no es descuido: sin tu código de activación
firmado, el .exe que se descarga no sirve de nada -queda bloqueado-, y el
manifiesto va firmado, así que nadie puede sustituirlo por otro.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
REPO_POR_DEFECTO = "kimonobob/MINAT"


def _buscar_gh() -> str:
    """`gh` en el PATH o donde lo deja el instalador de Windows."""
    encontrado = shutil.which("gh")
    if encontrado:
        return encontrado
    archivos_de_programa = os.environ.get("PROGRAMFILES", "C:/Program Files")
    candidato = Path(archivos_de_programa) / "GitHub CLI" / "gh.exe"
    if candidato.is_file():
        return str(candidato)
    raise SystemExit(
        "No encuentro `gh` (GitHub CLI). Instálalo con:\n  winget install --id GitHub.cli"
    )


def _interfaz_por_defecto() -> str:
    from app.core.config import settings

    for c in (settings.MINAT_POS_RUTA, str(RAIZ.parent / "chifaa")):
        if c and Path(c).expanduser().is_dir():
            return str(Path(c).expanduser())
    raise SystemExit("No encuentro la carpeta de la interfaz. Pásala con --interfaz.")


def main() -> None:
    p = argparse.ArgumentParser(description="Publica una actualización de MINAT en GitHub.")
    p.add_argument("--version", required=True, help="Versión nueva, ej. 0.4.5")
    p.add_argument("--notas", default="Mejoras y correcciones", help="Qué cambió")
    p.add_argument("--interfaz", default=None, help="Carpeta de la interfaz (def. el negocio)")
    p.add_argument("--sin-motor", action="store_true", help="Solo la interfaz, sin el programa")
    p.add_argument("--repo", default=REPO_POR_DEFECTO, help="dueño/repo de GitHub")
    args = p.parse_args()

    gh = _buscar_gh()

    # 1. Empaquetar y firmar.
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
    if not args.sin_motor:
        exe = RAIZ / "dist" / "MINAT.exe"
        if not exe.is_file():
            raise SystemExit(
                "No hay dist/MINAT.exe. Recompílalo antes:\n"
                "  python despliegue/construir_escritorio.py"
            )
        orden += ["--motor", str(exe)]
    if subprocess.run(orden, cwd=RAIZ).returncode != 0:
        raise SystemExit("Falló el empaquetado.")

    carpeta = RAIZ / f"release-{args.version}"
    archivos = [str(a) for a in sorted(carpeta.iterdir()) if a.is_file()]
    if not archivos:
        raise SystemExit(f"No hay nada que subir en {carpeta}")

    # 2. Subir el release. La etiqueta lleva "v" por convención.
    tag = f"v{args.version}"
    print(f"\nSubiendo {tag} a {args.repo}…")
    subir = subprocess.run(
        [
            gh,
            "release",
            "create",
            tag,
            *archivos,
            "--repo",
            args.repo,
            "--title",
            f"MINAT {args.version}",
            "--notes",
            args.notas,
        ],
        cwd=RAIZ,
    )
    if subir.returncode != 0:
        raise SystemExit(
            "\nNo se pudo crear el release. Si dice que no estás autenticado:\n"
            "  gh auth login\n"
            "Y si la etiqueta ya existe, sube el número de --version."
        )

    print()
    print("=" * 60)
    print(f"  Publicado: https://github.com/{args.repo}/releases/tag/{tag}")
    print()
    print("  Los locales con esta línea en su .env lo verán solo:")
    print(f"    MINAT_REPO_ACTUALIZACIONES={args.repo}")
    print("=" * 60)


if __name__ == "__main__":
    main()
