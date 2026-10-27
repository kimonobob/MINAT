"""Empaqueta y FIRMA una actualización de MINAT. SOLO para ti.

Prepara los archivos que se suben a un release de GitHub para que todas las
instalaciones se actualicen solas. Como firma con la clave privada, esto
corre en tu máquina y en ninguna otra.

Deja en `release-<version>/`:
  - interfaz.zip     (el sistema del local empaquetado)
  - MINAT.exe        (opcional: el motor nuevo, si lo incluyes)
  - manifiesto.json  (el índice FIRMADO: versión, archivos y sus huellas)

Después subes esos archivos a un release nuevo en GitHub, con la versión
como etiqueta. Eso es todo: los locales lo detectan y lo aplican.

Uso:
    python -m scripts.publicar_actualizacion --version 0.4.0 \
        --interfaz "C:/Users/eddy_/OneDrive/Documents/chifaa" \
        --notas "Arregla el redondeo del ticket"

    # incluyendo el motor:
    python -m scripts.publicar_actualizacion --version 0.4.0 \
        --interfaz "C:/.../chifaa" --motor "dist/MINAT.exe" --notas "..."
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization

CLAVE_PRIVADA = Path("secretos-licencias/clave-privada.pem")
IGNORAR = {".git", "node_modules", "__pycache__", ".DS_Store"}


def _sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def _zipear_interfaz(carpeta: Path, destino: Path) -> bytes:
    """Empaqueta la carpeta de la interfaz, sin la basura del proyecto."""
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as z:
        for ruta in sorted(carpeta.rglob("*")):
            if any(parte in IGNORAR for parte in ruta.parts):
                continue
            if ruta.is_file():
                z.write(ruta, ruta.relative_to(carpeta).as_posix())
    return destino.read_bytes()


def _firmar(payload: bytes) -> str:
    if not CLAVE_PRIVADA.exists():
        raise SystemExit(
            f"No encuentro la clave privada en {CLAVE_PRIVADA}. "
            "Créala con: python -m scripts.generar_llave_licencias"
        )
    privada = serialization.load_pem_private_key(CLAVE_PRIVADA.read_bytes(), password=None)
    return base64.urlsafe_b64encode(privada.sign(payload)).decode().rstrip("=")


def main() -> None:
    p = argparse.ArgumentParser(description="Empaqueta y firma una actualización de MINAT.")
    p.add_argument("--version", required=True, help="Versión nueva, ej. 0.4.0")
    p.add_argument("--interfaz", required=True, help="Carpeta de la interfaz (el chifa)")
    p.add_argument("--motor", help="Ruta al MINAT.exe nuevo (opcional)")
    p.add_argument("--notas", default="", help="Qué cambió (se le puede mostrar al local)")
    args = p.parse_args()

    salida = Path(f"release-{args.version}")
    salida.mkdir(exist_ok=True)

    datos: dict = {"version": args.version, "notas": args.notas}

    carpeta = Path(args.interfaz).expanduser()
    if not carpeta.is_dir():
        raise SystemExit(f"La carpeta de interfaz no existe: {carpeta}")
    zip_bytes = _zipear_interfaz(carpeta, salida / "interfaz.zip")
    datos["interfaz"] = {"archivo": "interfaz.zip", "sha256": _sha256(zip_bytes)}
    print(f"  interfaz.zip  ({len(zip_bytes) // 1024} KB)")

    if args.motor:
        exe = Path(args.motor).expanduser()
        if not exe.is_file():
            raise SystemExit(f"No encuentro el motor: {exe}")
        shutil.copy2(exe, salida / "MINAT.exe")
        datos["motor"] = {"archivo": "MINAT.exe", "sha256": _sha256(exe.read_bytes())}
        print(f"  MINAT.exe     ({exe.stat().st_size // (1024 * 1024)} MB)")

    # El manifiesto: se firma el JSON exacto y se guarda en base64 para que la
    # verificación no dependa de espacios ni del orden de las claves.
    payload = json.dumps(datos, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    manifiesto = {
        "payload": base64.urlsafe_b64encode(payload).decode().rstrip("="),
        "firma": _firmar(payload),
    }
    (salida / "manifiesto.json").write_text(
        json.dumps(manifiesto, ensure_ascii=False), encoding="utf-8"
    )
    print("  manifiesto.json (firmado)")

    print()
    print(f"Listo en {salida}/")
    print("Ahora, en GitHub:")
    print(f"  1. Crea un release nuevo con la etiqueta v{args.version}")
    print(f"  2. Sube los archivos de {salida}/ como assets del release")
    print("  3. Publícalo. Los locales lo detectarán y aplicarán solos.")
    print()


if __name__ == "__main__":
    main()
