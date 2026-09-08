"""Cifra los secretos que quedaron en claro de antes.

    python -m scripts.cifrar_secretos            # dice qué haría
    python -m scripts.cifrar_secretos --aplicar  # lo hace

Se corre una vez, después de configurar `MINAT_LLAVE_MAESTRA`. Recorre los
negocios y cifra lo que todavía esté en texto plano: la contraseña del
certificado y la clave SOL.

Es idempotente: lo que ya está cifrado se salta. Correrlo dos veces no hace
daño, y correrlo después de dar de alta un negocio nuevo tampoco —aunque no
haga falta, porque el alta ya cifra sola.
"""

from __future__ import annotations

import argparse

from sqlalchemy import select

from app.core.database import SesionLocal, crear_tablas
from app.core.secretos import esta_cifrado, hay_llave
from app.negocios.modelos import Negocio

CAMPOS = ("certificado_password", "sunat_password")


def main() -> None:
    analizador = argparse.ArgumentParser(description="Cifra los secretos en reposo")
    analizador.add_argument(
        "--aplicar",
        action="store_true",
        help="Sin esto solo informa, no toca la base.",
    )
    args = analizador.parse_args()

    if not hay_llave():
        raise SystemExit(
            "Falta MINAT_LLAVE_MAESTRA en el entorno. Genérala con:\n"
            "  python -m scripts.llave_maestra"
        )

    crear_tablas()
    sesion = SesionLocal()
    try:
        negocios = list(sesion.scalars(select(Negocio).order_by(Negocio.id)))
        pendientes = 0
        for negocio in negocios:
            for campo in CAMPOS:
                crudo = getattr(negocio, f"{campo}_cifrada")
                if not crudo or esta_cifrado(crudo):
                    continue
                pendientes += 1
                print(f"  {negocio.ruc}  {campo}: en claro -> se cifra")
                if args.aplicar:
                    # Pasa por la propiedad, que cifra al asignar.
                    setattr(negocio, campo, crudo)
        if args.aplicar:
            sesion.commit()

        if not pendientes:
            print(f"Nada que hacer: los {len(negocios)} negocio(s) ya están cifrados.")
        elif args.aplicar:
            print(f"\nListo: {pendientes} secreto(s) cifrados.")
        else:
            print(f"\n{pendientes} secreto(s) en claro. Corre con --aplicar para cifrarlos.")
    finally:
        sesion.close()


if __name__ == "__main__":
    main()
