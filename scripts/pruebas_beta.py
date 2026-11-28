"""Pruebas controladas contra SUNAT BETA, por el mismo camino que usa la caja.

Las pruebas de `tests/test_beta_real.py` arman los documentos a mano. Esto
no: crea un negocio de prueba en una base TEMPORAL y emite por la API de
MINAT, exactamente como lo haría el POS del negocio. Así lo que se prueba es
MINAT entero, no una pieza.

    SUNAT_ENABLE_LIVE_TESTS=true python -m scripts.pruebas_beta

Casos, uno detrás de otro y sin carga (beta es un servicio compartido):

    A  boleta de S/ 5.00
    B  factura de S/ 118.00 (100.00 + 18.00 de IGV)
    C  nota de crédito que anula la factura del caso B
    D  dos boletas más y el resumen diario del día, con su ticket

Nada toca la base ni el .env de esta máquina: todo queda en
data/archivo/beta-AAAAMMDD-HHMMSS/ (fuera de git): la base, los XML
firmados, las constancias y evidencia.json. El RUC es el ficticio de
pruebas y el certificado es autofirmado, que beta acepta (manual del
programador, 2.3). Las credenciales son las públicas de beta (MODDATOS).

Las series arrancan en un número derivado de la hora: beta recuerda lo que
ya recibió con este RUC, y repetir un número daría "registrado
previamente" en vez de probar algo.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
RUC = "20123456789"
CLAVE_PFX = "pruebas-beta"
ESPERAS_TICKET = (3, 5, 8, 13, 21)


def _habilitado() -> bool:
    return os.environ.get("SUNAT_ENABLE_LIVE_TESTS", "").strip().lower() in {"1", "true", "si"}


def _preparar(destino: Path) -> None:
    """Aísla la corrida ANTES de importar MINAT: base, carpeta y ambiente."""
    os.environ.update(
        DATABASE_URL=f"sqlite:///{(destino / 'beta.db').as_posix()}",
        SUNAT_ENV="beta",
        SUNAT_ALLOW_PRODUCTION="false",
        MINAT_RESPALDO_RUTA="",
        MINAT_CENTRAL_URL="",
        MINAT_REINTENTO_MINUTOS="0",
        MINAT_EXIGIR_LICENCIA="false",
    )
    # storage/xml y storage/cdr son relativos: que caigan en la carpeta de la
    # corrida. Y sin un .env en la carpeta, no se lee el de la máquina.
    os.chdir(destino)
    sys.path.insert(0, str(RAIZ))


def _producto(descripcion: str, precio: str) -> dict:
    return {
        "codigo": "P001",
        "descripcion": descripcion,
        "unidad_medida": "NIU",
        "cantidad": "1",
        "precio_unitario": precio,
        "afectacion_igv": "10",
    }


def _boleta(precio: str = "5.00") -> dict:
    return {
        "tipo": "03",
        "serie": "B001",
        "moneda": "PEN",
        "cliente": {
            "tipo_documento": "1",
            "numero_documento": "12345678",
            "nombre_razon_social": "CLIENTE DE PRUEBA",
        },
        "items": [_producto("Arroz chaufa (prueba)", precio)],
    }


def _factura() -> dict:
    return {
        "tipo": "01",
        "serie": "F001",
        "moneda": "PEN",
        "cliente": {
            "tipo_documento": "6",
            "numero_documento": "20601030013",
            "nombre_razon_social": "IMPORTACIONES DEL SUR SAC",
        },
        "items": [_producto("Servicio de prueba", "118.00")],
    }


def _resultado(caso: str, esperado: str, respuesta, inicio: float, **extra) -> dict:
    try:
        cuerpo = respuesta.json()
    except ValueError:
        cuerpo = {"texto": respuesta.text[:300]}
    detalle = cuerpo.get("detail", cuerpo) if isinstance(cuerpo, dict) else cuerpo
    datos = detalle if isinstance(detalle, dict) else {"mensaje": str(detalle)[:300]}
    return {
        "caso": caso,
        "esperado": esperado,
        "http": respuesta.status_code,
        "comprobante": datos.get("comprobante"),
        "estado": datos.get("estado"),
        "codigo": datos.get("codigo"),
        "descripcion": datos.get("descripcion") or datos.get("mensaje"),
        "observaciones": len(datos.get("observaciones") or []),
        "ms": round((time.perf_counter() - inicio) * 1000),
        **extra,
    }


def main() -> int:
    if not _habilitado():
        print("Pruebas en vivo apagadas. Para correrlas: SUNAT_ENABLE_LIVE_TESTS=true")
        return 2

    marca = datetime.now().strftime("%Y%m%d-%H%M%S")
    destino = RAIZ / "data" / "archivo" / f"beta-{marca}"
    destino.mkdir(parents=True)
    _preparar(destino)

    from fastapi.testclient import TestClient

    from app.core.config import settings
    from app.core.database import SesionLocal
    from app.main import app
    from app.negocios.servicio import crear_negocio, fijar_correlativo
    from app.tributacion.domain.enums import TipoComprobante
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    assert settings.SUNAT_ENV == "beta", "esta corrida solo habla con beta"

    sesion = SesionLocal()
    creado = crear_negocio(
        sesion,
        ruc=RUC,
        razon_social="MINAT PRUEBAS BETA SAC",
        nombre_comercial="MINAT Pruebas",
        direccion="Jr. Prueba 123",
        ubigeo="210101",
        departamento="PUNO",
        provincia="PUNO",
        distrito="PUNO",
        codigo_establecimiento="0000",
    )
    negocio = creado.negocio
    pfx = destino / "certificado-autofirmado.pfx"
    pfx.write_bytes(crear_certificado_autofirmado(ruc=RUC, password=CLAVE_PFX))
    negocio.certificado_ruta = str(pfx)
    negocio.certificado_password = CLAVE_PFX
    base = int(time.time()) % 90_000_000
    for tipo, serie in (
        (TipoComprobante.BOLETA, "B001"),
        (TipoComprobante.FACTURA, "F001"),
        (TipoComprobante.NOTA_CREDITO, "F001"),
    ):
        fijar_correlativo(sesion, negocio, tipo, serie, base)
    sesion.commit()

    cliente = TestClient(app)
    cliente.headers.update({"Authorization": f"Bearer {creado.llave}"})
    api = "/api/v1/tributacion"
    resultados = []

    inicio = time.perf_counter()
    r = cliente.post(f"{api}/enviar", json=_boleta())
    resultados.append(_resultado("A boleta S/ 5.00", "aceptado (código 0)", r, inicio))

    inicio = time.perf_counter()
    r = cliente.post(f"{api}/enviar", json=_factura())
    factura = r.json().get("comprobante") if r.status_code == 200 else None
    resultados.append(_resultado("B factura S/ 118.00", "aceptado (código 0)", r, inicio))

    if factura:
        serie, numero = factura.split("-")
        inicio = time.perf_counter()
        r = cliente.post(
            f"{api}/nota-credito",
            json={
                "serie": serie,
                "motivo": "ANULACION DE LA OPERACION - prueba controlada de MINAT",
                "afectado": {"tipo": "01", "serie": serie, "numero": int(numero)},
            },
        )
        resultados.append(_resultado("C nota de crédito", "aceptado (código 0)", r, inicio))
    else:
        resultados.append(
            {
                "caso": "C nota de crédito",
                "esperado": "aceptado",
                "http": None,
                "descripcion": "No se probó: la factura del caso B no fue aceptada",
            }
        )

    for precio in ("6.50", "8.00"):
        cliente.post(f"{api}/enviar", json=_boleta(precio))
    inicio = time.perf_counter()
    r = cliente.post(f"{api}/resumen/dia")
    ticket = r.json().get("ticket") if r.status_code == 200 else None
    resumen = _resultado(
        "D resumen diario (envío)",
        "ticket",
        r,
        inicio,
        ticket=ticket,
        informadas=r.json().get("informadas") if r.status_code == 200 else None,
    )
    resultados.append(resumen)
    if ticket:
        inicio = time.perf_counter()
        for espera in ESPERAS_TICKET:
            time.sleep(espera)
            r = cliente.get(f"{api}/ticket/{ticket}")
            if r.status_code != 200 or r.json().get("listo"):
                break
        resultados.append(
            _resultado(
                "D resumen diario (getStatus)",
                "aceptado (código 0)",
                r,
                inicio,
                ticket=ticket,
                listo=r.json().get("listo") if r.status_code == 200 else None,
            )
        )

    sesion.close()
    (destino / "evidencia.json").write_text(
        json.dumps(
            {
                "fecha": marca,
                "ambiente": "beta",
                "url": settings.SUNAT_BETA_URL,
                "ruc": RUC,
                "resultados": resultados,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Evidencia en {destino}")
    for fila in resultados:
        print(json.dumps(fila, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
