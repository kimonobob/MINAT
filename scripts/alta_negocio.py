"""Da de alta un negocio en MINAT y muestra su llave de acceso.

    python -m scripts.alta_negocio --ruc 20123456789 \
        --razon-social "CHIFA CUATRO DRAGONES SAC" \
        --direccion "Jr. Lima 123" --ubigeo 210101 \
        --departamento PUNO --provincia PUNO --distrito PUNO

La llave se imprime **una sola vez**: en la base queda solo su huella. Si el
negocio la pierde hay que emitir una nueva.
"""

from __future__ import annotations

import argparse

from app.core.database import SesionLocal, crear_tablas
from app.negocios.modelos import TASA_IGV_GENERAL, Segmento
from app.negocios.servicio import ErrorDeNegocio, crear_negocio


def main() -> None:
    analizador = argparse.ArgumentParser(description="Alta de un negocio en MINAT")
    analizador.add_argument("--ruc", required=True)
    analizador.add_argument("--razon-social", required=True)
    analizador.add_argument("--direccion", required=True)
    analizador.add_argument("--ubigeo", required=True, help="6 dígitos")
    analizador.add_argument("--departamento", required=True)
    analizador.add_argument("--provincia", required=True)
    analizador.add_argument("--distrito", required=True)
    analizador.add_argument("--nombre-comercial", default=None)
    analizador.add_argument(
        "--segmento",
        default=Segmento.RESTAURANTE.value,
        choices=[s.value for s in Segmento],
    )
    analizador.add_argument("--establecimiento", default="0000", help="Código de local")
    analizador.add_argument(
        "--tasa-igv",
        default=str(TASA_IGV_GENERAL),
        help="Porcentaje de IGV con el que emite el negocio (18 es la tasa general)",
    )
    analizador.add_argument("--certificado", default=None, help="Ruta al .pfx")
    analizador.add_argument("--certificado-password", default=None)
    args = analizador.parse_args()

    crear_tablas()
    sesion = SesionLocal()
    try:
        creado = crear_negocio(
            sesion,
            ruc=args.ruc,
            razon_social=args.razon_social,
            nombre_comercial=args.nombre_comercial,
            direccion=args.direccion,
            ubigeo=args.ubigeo,
            departamento=args.departamento,
            provincia=args.provincia,
            distrito=args.distrito,
            segmento=Segmento(args.segmento),
            codigo_establecimiento=args.establecimiento,
            tasa_igv=args.tasa_igv,
        )
        if args.certificado:
            creado.negocio.certificado_ruta = args.certificado
            creado.negocio.certificado_password = args.certificado_password
            sesion.commit()
    except ErrorDeNegocio as error:
        raise SystemExit(f"No se pudo dar de alta: {error}") from error
    finally:
        sesion.close()

    print(f"Negocio dado de alta: {creado.negocio.razon_social} ({creado.negocio.ruc})")
    print(f"Segmento: {creado.negocio.segmento}")
    print(f"Tasa de IGV: {creado.negocio.tasa_igv:.2f}%")
    print()
    print("LLAVE DE ACCESO (se muestra una sola vez):")
    print(f"  {creado.llave}")
    print()
    print("Uso:")
    print(f'  curl -H "Authorization: Bearer {creado.llave}" ...')


if __name__ == "__main__":
    main()
