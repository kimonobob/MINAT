"""Deja MINAT como recién instalado: sin negocios, sin comprobantes, sin nada.

    python -m scripts.reiniciar --si-estoy-seguro

Sirve para volver a empezar cuando la base está llena de pruebas y uno
quiere ver el sistema como lo verá el primer día de un local de verdad.

**Esto borra datos tributarios.** Un comprobante emitido y aceptado hay
obligación de conservarlo, así que este script:

1. Nunca corre sin `--si-estoy-seguro`. No hay confirmación interactiva
   porque una confirmación interactiva se responde que sí sin leerla.
2. Copia todo a `MINAT_RESPALDO_RUTA` antes de tocar nada, con la fecha en
   el nombre. Si no hay respaldo configurado, se niega a seguir.
3. Refuse a correr si `SUNAT_ENV` es producción. En producción esto no se
   usa: lo que se emitió, se emitió.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete

from app.core import respaldo
from app.core.config import settings
from app.core.database import SesionLocal, crear_tablas
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio, Serie
from app.negocios.resumenes import ResumenEnviado

CARPETAS_DE_DOCUMENTOS = ("storage/xml", "storage/cdr", "storage/pdf")


def respaldar() -> Path:
    """Copia la base y los documentos antes de borrarlos."""
    if not settings.MINAT_RESPALDO_RUTA:
        raise SystemExit(
            "No hay MINAT_RESPALDO_RUTA configurada. Borrar comprobantes sin haberlos "
            "copiado antes no es una opción: configúrala en el .env y vuelve a intentar."
        )
    destino = (
        Path(settings.MINAT_RESPALDO_RUTA).expanduser()
        / f"antes-de-reiniciar-{datetime.now():%Y%m%d-%H%M%S}"
    )
    destino.mkdir(parents=True, exist_ok=True)

    # Con la API de respaldo de SQLite y no con copy2: lo reciente vive en
    # minat.db-wal, y copiar solo minat.db daba una base vieja.
    base = Path(settings.DATABASE_URL.split("///")[-1])
    if base.is_file():
        respaldo.copiar_base(base, destino / base.name)
    for carpeta in CARPETAS_DE_DOCUMENTOS:
        origen = Path(carpeta)
        if origen.is_dir():
            shutil.copytree(origen, destino / origen.name, dirs_exist_ok=True)
    return destino


def vaciar_base() -> dict[str, int]:
    """Borra en orden de dependencia: primero lo que apunta, después lo apuntado."""
    sesion = SesionLocal()
    borrados = {}
    try:
        for modelo in (ComprobanteEmitido, ResumenEnviado, Serie, Negocio):
            borrados[modelo.__tablename__] = sesion.execute(delete(modelo)).rowcount
        sesion.commit()
    finally:
        sesion.close()
    return borrados


def vaciar_documentos() -> int:
    """Saca los XML y los CDR del disco, dejando las carpetas en su sitio."""
    borrados = 0
    for carpeta in CARPETAS_DE_DOCUMENTOS:
        raiz = Path(carpeta)
        if not raiz.is_dir():
            continue
        for hijo in raiz.iterdir():
            if hijo.name == ".gitkeep":
                continue
            if hijo.is_dir():
                borrados += sum(1 for _ in hijo.rglob("*") if _.is_file())
                shutil.rmtree(hijo, ignore_errors=True)
            else:
                hijo.unlink(missing_ok=True)
                borrados += 1
    return borrados


def main() -> None:
    analizador = argparse.ArgumentParser(description="Deja MINAT como recién instalado")
    analizador.add_argument(
        "--si-estoy-seguro",
        action="store_true",
        help="Obligatorio. Sin esto no borra nada.",
    )
    args = analizador.parse_args()

    if settings.SUNAT_ENV.lower().startswith("prod"):
        raise SystemExit(
            "SUNAT_ENV es producción. Acá lo que se emitió, se emitió: este script no corre."
        )
    if not args.si_estoy_seguro:
        print(__doc__)
        raise SystemExit("Falta --si-estoy-seguro. No se borró nada.")

    crear_tablas()
    destino = respaldar()
    print(f"Respaldado en: {destino}")

    borrados = vaciar_base()
    for tabla, cantidad in borrados.items():
        print(f"  {tabla}: {cantidad} fila(s) borradas")
    print(f"  documentos en disco: {vaciar_documentos()} archivo(s) borrados")

    print("\nMINAT quedó como recién instalado. Da de alta un negocio con:")
    print("  python -m scripts.alta_negocio --ruc ... --razon-social ...")


if __name__ == "__main__":
    sys.exit(main())
