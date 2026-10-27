"""Saca ahora una foto de la base, sin esperar a la de cada hora.

    python -m scripts.respaldar             # foto nueva en MINAT_RESPALDO_RUTA/base
    python -m scripts.respaldar --listar    # qué fotos hay

Sirve antes de algo delicado (actualizar, mover la instalación de equipo) y
para comprobar que el respaldo está bien configurado. Las fotos que se sacan
a mano no se podan nunca: se borran a mano.

A diferencia de la de cada hora, esta revisa el contenido de cada XML del
espejo contra lo registrado al emitir, y repone el que esté mal.

Se corre desde la carpeta de datos de la instalación, como los demás.
"""

from __future__ import annotations

import argparse
import sys

from app.core import respaldo


def main(argumentos: list[str] | None = None) -> int:
    partes = argparse.ArgumentParser(description="Saca una foto de la base hacia el respaldo")
    partes.add_argument("--listar", action="store_true", help="Solo muestra las fotos que hay")
    opciones = partes.parse_args(argumentos)

    try:
        if opciones.listar:
            todas = respaldo.fotos()
            if not todas:
                print(f"No hay fotos de la base en {respaldo.raiz() / respaldo.FOTOS}.")
                return 1
            for foto in todas:
                negocios = len(foto.manifiesto.get("negocios", []))
                print(f"{foto.nombre}  {foto.motivo:<10}  {negocios} negocio(s)")
            return 0
        foto = respaldo.tomar("manual", a_fondo=True)
    except respaldo.ErrorDeRespaldo as error:
        print(error)
        return 2

    base = foto.manifiesto["base"]
    print(f"Foto guardada: {foto.archivo}")
    print(f"  base: {base['bytes']} bytes, integrity_check {base['integridad']}")
    print(f"  comprobantes: {base['tablas'].get('comprobantes', 0)}")
    espejo = foto.manifiesto["espejo"]
    print(f"  archivos que le faltaban al espejo y se copiaron: {espejo['copiados']}")
    for reparado in espejo["reparados"]:
        print(f"  repuesto en el respaldo con el registrado (el otro quedó al lado): {reparado}")
    if espejo["distintos"]:
        distintos = len(espejo["distintos"])
        print(f"  OJO: {distintos} archivo(s) del respaldo no coinciden con los del equipo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
