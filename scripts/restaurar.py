"""Restaura una instalación de MINAT desde su respaldo.

    python -m scripts.restaurar --desde D:/MINAT-respaldo --hacia C:/MINAT/MINAT-datos
    python -m scripts.restaurar --desde ... --hacia ... --foto minat-20261027-150000
    python -m scripts.restaurar --desde ... --hacia ... --reemplazar

Junta la foto más nueva de la base con los XML, constancias y certificados
del espejo, adelanta las series que hayan quedado atrás y revisa que lo
restaurado pueda volver a emitir. Deja un informe en la carpeta destino.

Antes de correrlo, en esta máquina tiene que estar la MISMA llave maestra
(MINAT_LLAVE_MAESTRA) que tenía la instalación respaldada. El respaldo no la
lleva, a propósito: sin ella, la contraseña del certificado, la clave SOL y
las llaves de las cajas no abren y hay que volver a cargarlas a mano.

Con --reemplazar, lo que haya en el destino se mueve a
antes-de-restaurar-<fecha>; nunca se borra. Cierra MINAT antes.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from app.core.respaldo import ErrorDeRespaldo
from app.core.restauracion import ErrorDeRestauracion, restaurar


def main(argumentos: list[str] | None = None) -> int:
    partes = argparse.ArgumentParser(description="Restaura MINAT desde su respaldo")
    partes.add_argument("--desde", required=True, help="La carpeta de respaldo")
    partes.add_argument("--hacia", required=True, help="La carpeta de datos a restaurar")
    partes.add_argument("--foto", help="Una foto en particular (por defecto, la más nueva)")
    partes.add_argument(
        "--reemplazar",
        action="store_true",
        help="Si el destino tiene datos, apartarlos (sin borrar) y restaurar igual",
    )
    opciones = partes.parse_args(argumentos)

    try:
        informe = restaurar(
            Path(opciones.desde),
            Path(opciones.hacia),
            foto=opciones.foto,
            reemplazar=opciones.reemplazar,
        )
    except (ErrorDeRestauracion, ErrorDeRespaldo) as error:
        print(f"No se restauró: {error}")
        return 2

    imprimir(informe)
    return 0 if informe.lista_para_emitir else 1


def imprimir(informe) -> None:
    foto = informe.foto
    revision = informe.revision
    print(f"Restaurado en {informe.destino}")
    print(f"  foto: {foto['nombre']} ({foto['creado_en']}, MINAT {foto['minat_version']})")
    if informe.apartado:
        print(f"  lo que había quedó en {informe.apartado}")
    archivos = informe.archivos
    print(
        f"  archivos: {archivos.get('xml', 0)} XML, {archivos.get('cdr', 0)} constancias, "
        f"{archivos.get('certificates', 0)} certificado(s)"
    )
    print(f"  comprobantes en la base: {revision.conteos.get('comprobantes', 0)}")
    for ajuste in informe.correlativos_adelantados:
        print(
            f"  serie {ajuste['serie']} (tipo {ajuste['tipo']}) de {ajuste['ruc']}: "
            f"adelantada de {ajuste['antes']} a {ajuste['ahora']}"
        )
    secretos = revision.secretos
    abren, cifrados = secretos["abren"], secretos["cifrados"]
    print(f"  secretos que abren con la llave maestra: {abren} de {cifrados}")
    for certificado in revision.certificados:
        vence = f", vence el {certificado['vence']}" if certificado.get("vence") else ""
        print(f"  certificado de {certificado['ruc']}: {certificado['estado']}{vence}")

    for aviso in revision.avisos:
        print(f"  [aviso] {aviso}")
    for problema in revision.problemas:
        print(f"  [PROBLEMA] {problema}")
    if informe.lista_para_emitir:
        print("\nLista para emitir. Arranca MINAT con esa carpeta de datos.")
    else:
        print("\nRestaurada, pero NO está lista para emitir: resuelve los problemas de arriba.")


if __name__ == "__main__":
    sys.exit(main())
