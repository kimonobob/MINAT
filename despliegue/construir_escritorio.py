"""Empaqueta MINAT en un solo .exe con su propia ventana. Doble clic y app.

    python -m despliegue.construir_escritorio

Deja `dist/MINAT.exe`: el intérprete, todas las librerías, las páginas de la
consola y el motor de ventana, todo dentro. En la PC del negocio no se
instala Python ni nada — se copia el .exe y se abre como cualquier programa.

Cada bandera tapa un fallo concreto:

- `--windowed`: sin ventana negra. Es lo que convierte esto en una app y no
  en «un servidor con una consola detrás».
- `--icon`: el quipu de la marca en la barra de tareas y el explorador.
- `--add-data app/web`: las páginas de la consola NO son código; sin esto el
  .exe abre una ventana en blanco.
- `--add-data minat.ico`: el ícono también se usa DENTRO, para la ventana.
- `--collect-all webview`: pywebview trae archivos y DLLs del motor de
  ventana que el empaquetador no ve solos; sin ellos la ventana no abre.
- `--collect-all clr_loader` + pythonnet: el puente con el WebView2 de
  Windows. Es la pieza que dibuja la ventana en Windows 10 y 11.
- `--collect-submodules uvicorn` / `app`: lo que se carga por nombre en
  tiempo de ejecución y el empaquetador no rastrea.
- `--add-data migraciones` + `alembic.ini` + Alembic: sin ellos el .exe no
  podía poner al día una base anotada en una revisión vieja, y la
  reconciliaba a mano sin correr las migraciones (reauditoría, REAUD-02).
  Las migraciones se cargan desde archivos, así que Alembic va entero.
- `scripts.revisar_produccion`: la revisión que corre en cada arranque.

Construye para el sistema donde se corre: en Windows da un .exe de Windows.
No se puede generar el de Windows desde otro sistema —límite de PyInstaller—
y para un local peruano el Windows es justo lo que hace falta.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def _ruta_de_la_interfaz() -> Path | None:
    """Dónde está la interfaz del local (el POS de restaurante), para empaquetarla DENTRO del .exe.

    Así el .exe funciona recién copiado a otra PC: trae la interfaz adentro
    y no depende de una carpeta que solo existe en la máquina de desarrollo.
    Se toma de MINAT_POS_RUTA (entorno o .env) y, si no, del vecino `chifaa`.
    """
    candidatos = [os.environ.get("MINAT_POS_RUTA")]
    env = RAIZ / ".env"
    if env.exists():
        for linea in env.read_text(encoding="utf-8", errors="replace").splitlines():
            if linea.strip().startswith("MINAT_POS_RUTA="):
                candidatos.append(linea.split("=", 1)[1].strip())
    candidatos.append(str(RAIZ.parent / "chifaa"))
    for c in candidatos:
        if c and Path(c).expanduser().is_dir():
            return Path(c).expanduser()
    return None


# Lo que NO viaja al local: el repositorio (su historial tuvo la llave de
# Supabase), las herramientas de desarrollo y la documentación interna. Lo
# que queda se sirve en /local a cualquiera de la red del local.
FUERA_DEL_LOCAL = {"emulador", "servir.py", "arrancar.bat", "README.md", "node_modules"}


def _de_desarrollo(nombre: str) -> bool:
    return nombre.startswith(".") or nombre in FUERA_DEL_LOCAL or nombre.endswith(".sql")


def preparar_interfaz(origen: Path, destino: Path) -> Path:
    """Copia el sistema del local SIN lo de desarrollo, para empaquetar esa copia."""
    import shutil

    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(
        origen, destino, ignore=lambda _carpeta, nombres: [n for n in nombres if _de_desarrollo(n)]
    )
    return destino


def main(argumentos: list[str] | None = None) -> int:
    import argparse

    lector = argparse.ArgumentParser(description="Construye MINAT.exe")
    lector.add_argument(
        "--salida",
        type=Path,
        default=RAIZ / "dist",
        help="dónde dejar el .exe (por defecto dist/). Para probar una construcción "
        "sin pisar la que se reparte.",
    )
    args = lector.parse_args(argumentos)
    salida = args.salida.resolve()

    if sys.platform != "win32":
        print("Aviso: la ventana nativa es para Windows. En otro sistema el .exe")
        print("se construye pero la ventana puede no comportarse igual.\n")

    sep = ";" if sys.platform == "win32" else ":"
    web = RAIZ / "app" / "web"
    icono = RAIZ / "despliegue" / "minat.ico"

    if not icono.is_file():
        print("Falta el ícono; generándolo…")
        from despliegue.icono import generar

        generar(icono)

    interfaz = _ruta_de_la_interfaz()
    interfaz_arg: list[str] = []
    if interfaz:
        # Viaja como "interfaz" dentro del .exe; el arranque la copia a
        # MINAT-datos/interfaz en la PC nueva. Ver escritorio_app.
        limpia = preparar_interfaz(interfaz, RAIZ / "build" / "interfaz-del-local")
        interfaz_arg = ["--add-data", f"{limpia}{sep}interfaz"]
        print(f"Empaquetando la interfaz del local desde: {interfaz} (sin .git ni desarrollo)")
    else:
        print("AVISO: no encontré la interfaz del local; el .exe saldrá SIN interfaz.")
        print("       Pon MINAT_POS_RUTA en el .env o deja 'chifaa' junto al proyecto.")

    orden = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(salida),
        "--workpath",
        str(
            RAIZ / "build" if salida == RAIZ / "dist" else salida.parent / f"{salida.name}-trabajo"
        ),
        "--onefile",
        "--name",
        "MINAT",
        "--windowed",
        "--icon",
        str(icono),
        "--add-data",
        f"{web}{sep}app/web",
        "--add-data",
        f"{icono}{sep}.",
        "--add-data",
        f"{RAIZ / 'migraciones'}{sep}migraciones",
        "--add-data",
        f"{RAIZ / 'alembic.ini'}{sep}.",
        *interfaz_arg,
        "--collect-all",
        "webview",
        "--collect-all",
        "httpx",
        "--collect-all",
        "certifi",
        "--collect-all",
        "clr_loader",
        "--collect-submodules",
        "uvicorn",
        "--collect-submodules",
        "app",
        "--collect-all",
        "cryptography",
        "--hidden-import",
        "clr",
        "--collect-submodules",
        "alembic",
        "--hidden-import",
        "logging.config",
        "--hidden-import",
        "scripts.revisar_produccion",
        # MINAT.exe --restaurar: restaurar en otra PC sin instalar Python.
        "--hidden-import",
        "scripts.restaurar",
        str(RAIZ / "despliegue" / "escritorio_app.py"),
    ]

    print("Construyendo MINAT.exe (ventana nativa) — un par de minutos…\n")
    resultado = subprocess.run(orden, cwd=RAIZ)
    if resultado.returncode != 0:
        print("\nLa construcción falló. Revisa el detalle de arriba.")
        return resultado.returncode

    exe = salida / ("MINAT.exe" if sys.platform == "win32" else "MINAT")
    print("\n" + "=" * 58)
    print("Listo:", exe)
    print("Doble clic y se abre la ventana de MINAT. Sin consola.")
    print("Al lado se crea MINAT-datos: esa carpeta es la que se respalda.")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
