"""Monta una cartera de negocios para probar MINAT de punta a punta.

No es una demo con datos pintados: da de alta negocios de verdad en la base,
le genera a cada uno su propio certificado y sus series. Después
`scripts/dia_de_servicio.py` los hace emitir contra el ambiente beta de
SUNAT, con firma real y CDR real.

    python -m scripts.cartera_de_prueba

Los RUC son ficticios y los certificados autofirmados: sirven en beta, que
no exige un certificado acreditado (manual del programador, 2.3). Nada de
esto vale para producción.

Las llaves de acceso se escriben en `storage/llaves_prueba.json`, que está
excluido de git. Es la única vez que existen en claro: en la base solo queda
su huella.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.core.database import SesionLocal, crear_tablas
from app.negocios.modelos import Segmento
from app.negocios.servicio import ErrorDeNegocio, crear_negocio, fijar_correlativo
from app.tributacion.domain.enums import TipoComprobante
from scripts.certificado_pruebas import crear_certificado_autofirmado

CERTIFICADOS = Path("storage/certificates")
LLAVES = Path("storage/llaves_prueba.json")

# La cartera. El negocio es el cliente real; los demás son los vecinos que
# harían de MINAT algo más que un sistema para un solo restaurante.
CARTERA = [
    {
        "ruc": "20123456789",
        "razon_social": "CHIFA CUATRO DRAGONES SAC",
        "nombre_comercial": "Chifa Cuatro Dragones",
        "segmento": Segmento.RESTAURANTE,
        "direccion": "Jr. Lima 123",
        "ubigeo": "210101",
        "departamento": "PUNO",
        "provincia": "PUNO",
        "distrito": "PUNO",
        "establecimiento": "0001",
        "series": {TipoComprobante.BOLETA: "B001", TipoComprobante.FACTURA: "F001"},
    },
    {
        "ruc": "20456789012",
        "razon_social": "POLLERIA EL BRASERO EIRL",
        "nombre_comercial": "El Brasero",
        "segmento": Segmento.RESTAURANTE,
        "direccion": "Av. Huancane 455",
        "ubigeo": "211101",
        "departamento": "PUNO",
        "provincia": "SAN ROMAN",
        "distrito": "JULIACA",
        "establecimiento": "0001",
        "series": {TipoComprobante.BOLETA: "B001", TipoComprobante.FACTURA: "F001"},
    },
    {
        "ruc": "10412345678",
        "razon_social": "BODEGA DONA ROSA",
        "nombre_comercial": "Bodega Dona Rosa",
        "segmento": Segmento.BODEGA,
        "direccion": "Jr. Deustua 610",
        "ubigeo": "210101",
        "departamento": "PUNO",
        "provincia": "PUNO",
        "distrito": "PUNO",
        "establecimiento": "0000",
        "series": {TipoComprobante.BOLETA: "B001"},
    },
    {
        "ruc": "20512345671",
        "razon_social": "RESTAURANTE TITIKAKA SRL",
        "nombre_comercial": "Titikaka",
        "segmento": Segmento.RESTAURANTE,
        "direccion": "Av. Costanera 88",
        "ubigeo": "210101",
        "departamento": "PUNO",
        "provincia": "PUNO",
        "distrito": "PUNO",
        "establecimiento": "0001",
        "series": {TipoComprobante.BOLETA: "B001", TipoComprobante.FACTURA: "F001"},
    },
    {
        "ruc": "20601234561",
        "razon_social": "MINIMARKET ALTIPLANO EIRL",
        "nombre_comercial": "Minimarket Altiplano",
        "segmento": Segmento.BODEGA,
        "direccion": "Jr. San Martin 220",
        "ubigeo": "211101",
        "departamento": "PUNO",
        "provincia": "SAN ROMAN",
        "distrito": "JULIACA",
        "establecimiento": "0001",
        "series": {TipoComprobante.BOLETA: "B001"},
    },
]


def certificado_para(ruc: str, razon_social: str, password: str) -> Path:
    """Un certificado por negocio. No se comparte: es su firma, no la de MINAT."""
    CERTIFICADOS.mkdir(parents=True, exist_ok=True)
    destino = CERTIFICADOS / f"{ruc}.pfx"
    if not destino.exists():
        destino.write_bytes(
            crear_certificado_autofirmado(ruc=ruc, razon_social=razon_social, password=password)
        )
    return destino


def main() -> None:
    analizador = argparse.ArgumentParser(description=__doc__)
    analizador.add_argument(
        "--password-certificado",
        default="minat",
        help="Clave de los .pfx generados (solo pruebas)",
    )
    argumentos = analizador.parse_args()

    crear_tablas()
    sesion = SesionLocal()
    inventario: dict[str, dict] = {}
    nuevos = 0

    try:
        for ficha in CARTERA:
            try:
                creado = crear_negocio(
                    sesion,
                    ruc=ficha["ruc"],
                    razon_social=ficha["razon_social"],
                    nombre_comercial=ficha["nombre_comercial"],
                    direccion=ficha["direccion"],
                    ubigeo=ficha["ubigeo"],
                    departamento=ficha["departamento"],
                    provincia=ficha["provincia"],
                    distrito=ficha["distrito"],
                    segmento=ficha["segmento"],
                    codigo_establecimiento=ficha["establecimiento"],
                )
            except ErrorDeNegocio:
                # Ya estaba. La llave no se puede recuperar: solo hay huella.
                print(f"  ya existe   {ficha['ruc']}  {ficha['razon_social']}")
                continue

            negocio = creado.negocio
            negocio.certificado_ruta = str(
                certificado_para(
                    ficha["ruc"], ficha["razon_social"], argumentos.password_certificado
                )
            )
            negocio.certificado_password = argumentos.password_certificado

            for tipo, serie in ficha["series"].items():
                fijar_correlativo(sesion, negocio, tipo, serie, 0)
            sesion.commit()

            inventario[ficha["ruc"]] = {
                "nombre": ficha["razon_social"],
                "llave": creado.llave,
                "series": {tipo.value: serie for tipo, serie in ficha["series"].items()},
            }
            nuevos += 1
            print(f"  alta        {ficha['ruc']}  {ficha['razon_social']}")
    finally:
        sesion.close()

    if inventario:
        previas = json.loads(LLAVES.read_text("utf-8")) if LLAVES.exists() else {}
        previas.update(inventario)
        LLAVES.parent.mkdir(parents=True, exist_ok=True)
        LLAVES.write_text(json.dumps(previas, indent=2, ensure_ascii=False), "utf-8")

    print()
    print(f"Negocios nuevos: {nuevos} de {len(CARTERA)}")
    print(f"Llaves en: {LLAVES}  (excluido de git; no lo compartas)")


if __name__ == "__main__":
    main()
