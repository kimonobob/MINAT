"""Revisa que cada XML firmado y cada constancia sigan intactos en el disco.

    python -m scripts.verificar_integridad
    python -m scripts.verificar_integridad --ruc 20123456789

Se corre desde la carpeta de datos de la instalación (donde están `data/`
y `storage/`): las rutas del registro son relativas a ella. En la app de
escritorio esa carpeta es MINAT-datos.

Sale con código 1 si encuentra algo crítico (un XML que falta, alterado o
reemplazado), para que una tarea programada pueda avisar. Sirve también
después de restaurar un respaldo: es la forma de saber que volvió entero.
No modifica nada.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import select

from app.core.database import SesionLocal, registrar_modelos
from app.negocios.modelos import Negocio
from app.tributacion.integridad import CRITICA, revisar


def main() -> int:
    partes = argparse.ArgumentParser(description="Verifica los XML y CDR guardados")
    partes.add_argument("--ruc", help="Solo los comprobantes de este negocio")
    opciones = partes.parse_args()

    registrar_modelos()
    sesion = SesionLocal()
    try:
        negocio = None
        if opciones.ruc:
            negocio = sesion.scalar(select(Negocio).where(Negocio.ruc == opciones.ruc))
            if negocio is None:
                print(f"No hay ningún negocio con RUC {opciones.ruc}.")
                return 2
        hallazgos = revisar(sesion, negocio)
    finally:
        sesion.close()

    if not hallazgos:
        print("Todo intacto: cada XML verifica su firma y cada aceptado tiene su constancia.")
        return 0
    for h in hallazgos:
        print(f"[{h.severidad}] {h.ruc} {h.comprobante} {h.tipo}: {h.detalle}")
    criticos = sum(1 for h in hallazgos if h.severidad == CRITICA)
    print(f"\n{len(hallazgos)} hallazgo(s), {criticos} crítico(s).")
    return 1 if criticos else 0


if __name__ == "__main__":
    sys.exit(main())
