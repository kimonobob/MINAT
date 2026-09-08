"""Hace que la cartera de prueba emita un día entero contra SUNAT beta.

Esto no simula nada del lado de SUNAT: cada comprobante se firma con el
certificado del negocio, viaja por SOAP al ambiente beta y vuelve con su CDR
real. Lo único ficticio son los RUC y el certificado, que es autofirmado
porque beta no exige uno acreditado.

    python -m scripts.dia_de_servicio                    # todo el día
    python -m scripts.dia_de_servicio --solo 20123456789 # un negocio
    python -m scripts.dia_de_servicio --sin-resumen      # sin cerrar el día

Requiere el servidor levantado (`python run.py`) y la cartera creada
(`python -m scripts.cartera_de_prueba`).

El cierre del día envía el resumen diario de las boletas y espera el ticket,
que es la parte del flujo que más se rompe en producción: es asíncrona.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

LLAVES = Path("storage/llaves_prueba.json")
BASE_POR_DEFECTO = "http://127.0.0.1:8000/api/v1"

# --- las cartas -------------------------------------------------------------
#
# Precios de Puno y Juliaca, con IGV incluido: es como los ve el cliente y
# como los teclea la caja. MINAT desagrega la base y el impuesto.

CARTAS = {
    "20123456789": {
        "CH01": ("Arroz chaufa de pollo", "NIU", "18.00"),
        "CH02": ("Aeropuerto especial", "NIU", "24.00"),
        "CH03": ("Tallarin saltado con pollo", "NIU", "20.00"),
        "CH04": ("Sopa wantan", "NIU", "15.00"),
        "CH05": ("Chi jau kay", "NIU", "26.00"),
        "CH06": ("Chancho con tamarindo", "NIU", "25.00"),
        "CH07": ("Wantan frito (8 unidades)", "NIU", "12.00"),
        "BE01": ("Inca Kola 500 ml", "NIU", "5.00"),
        "BE02": ("Te de anis", "NIU", "3.00"),
        "AC01": ("Porcion de arroz blanco", "NIU", "5.00"),
    },
    "20456789012": {
        "PO01": ("Pollo a la brasa entero con papas", "NIU", "62.00"),
        "PO02": ("Medio pollo a la brasa", "NIU", "34.00"),
        "PO03": ("Cuarto de pollo con papas", "NIU", "19.00"),
        "PO04": ("Mostrito", "NIU", "15.00"),
        "BE01": ("Chicha morada de jarra", "LTR", "12.00"),
        "BE02": ("Inca Kola 1.5 L", "NIU", "9.00"),
        "AC01": ("Ensalada de la casa", "NIU", "8.00"),
    },
    "10412345678": {
        "AB01": ("Aceite vegetal 1 L", "NIU", "11.50"),
        "AB02": ("Arroz extra 5 kg", "NIU", "24.00"),
        "AB03": ("Azucar rubia", "KGM", "4.50"),
        "AB04": ("Fideo spaghetti 500 g", "NIU", "3.80"),
        "LI01": ("Detergente en polvo 800 g", "NIU", "9.90"),
        "BE01": ("Gaseosa 1.5 L", "NIU", "8.50"),
        "BE02": ("Agua mineral 625 ml", "NIU", "2.00"),
    },
    "20512345671": {
        "TI01": ("Trucha frita con guarnicion", "NIU", "32.00"),
        "TI02": ("Ceviche de trucha", "NIU", "35.00"),
        "TI03": ("Chairo punteno", "NIU", "18.00"),
        "TI04": ("Alpaca a la plancha", "NIU", "42.00"),
        "TI05": ("Quinua atamalada", "NIU", "22.00"),
        "BE01": ("Mate de coca", "NIU", "4.00"),
        "BE02": ("Cerveza 620 ml", "NIU", "12.00"),
    },
    "20601234561": {
        "MA01": ("Leche evaporada 400 g", "NIU", "4.60"),
        "MA02": ("Conserva de atun 170 g", "NIU", "6.90"),
        "MA03": ("Papel higienico x4", "NIU", "7.50"),
        "MA04": ("Galleta de soda x6", "NIU", "3.60"),
        "MA05": ("Yogurt bebible 1 L", "LTR", "9.80"),
        "BE01": ("Gaseosa 500 ml", "NIU", "3.50"),
    },
}


def dni(numero: str, nombre: str) -> dict:
    return {"tipo_documento": "1", "numero_documento": numero, "nombre_razon_social": nombre}


def ruc(numero: str, nombre: str, direccion: str | None = None) -> dict:
    cliente = {"tipo_documento": "6", "numero_documento": numero, "nombre_razon_social": nombre}
    if direccion:
        cliente["direccion"] = direccion
    return cliente


# --- el día -----------------------------------------------------------------
#
# Cada entrada es un pedido: a quién se le vendió y qué llevó. Las cantidades
# van con el código de la carta, como las teclearía la caja.

SERVICIO: dict[str, list[dict]] = {
    "20123456789": [
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("41235678", "JUAN PEREZ QUISPE"),
            "items": [("CH01", 2), ("BE01", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("70123456", "ROSA MAMANI APAZA"),
            "items": [("CH04", 1), ("CH03", 1), ("BE02", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("45678123", "MARIA CHOQUE LIMA"),
            "items": [("CH02", 1), ("CH07", 1), ("BE01", 1)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("48123765", "LUIS TICONA VILCA"),
            "items": [("CH05", 1), ("CH06", 1), ("AC01", 2), ("BE01", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("72345891", "ELENA CONDORI HUANCA"),
            "items": [("CH01", 1), ("CH04", 1)],
            "observaciones": "Para llevar",
        },
        {
            "tipo": "01",
            "serie": "F001",
            "cliente": ruc("20447382791", "TRANSPORTES ALTIPLANO SAC", "Av. El Sol 455, Puno"),
            "items": [("CH02", 8), ("BE01", 8)],
            "observaciones": "Almuerzo de personal, orden de compra 2026-0812",
        },
        {
            "tipo": "01",
            "serie": "F001",
            "cliente": ruc(
                "20600112233", "AGENCIA DE VIAJES INTI TOURS EIRL", "Jr. Tacna 340, Puno"
            ),
            "items": [("CH03", 12), ("CH07", 6), ("BE01", 12)],
            "observaciones": "Grupo de 12 pasajeros",
        },
    ],
    "20456789012": [
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("42871905", "PEDRO YUCRA CALLA"),
            "items": [("PO02", 1), ("BE02", 1)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("71209384", "SONIA PARI ZAPANA"),
            "items": [("PO03", 2), ("BE01", 1)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("40918273", "CARLOS FLORES MAMANI"),
            "items": [("PO01", 1), ("AC01", 2), ("BE02", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("73819204", "GLORIA CUTIPA ARAPA"),
            "items": [("PO04", 3)],
        },
        {
            "tipo": "01",
            "serie": "F001",
            "cliente": ruc("20531234567", "HOTEL LAGO AZUL EIRL", "Av. Costanera 120, Puno"),
            "items": [("PO01", 6), ("BE01", 6)],
            "observaciones": "Cena de delegacion",
        },
    ],
    "10412345678": [
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("41902837", "NORMA HUANCA SUCA"),
            "items": [("AB01", 1), ("AB03", 2), ("BE02", 3)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("70918234", "VICTOR APAZA CHOQUE"),
            "items": [("AB02", 1), ("LI01", 1)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("44029183", "IRMA QUISPE CALSIN"),
            "items": [("AB04", 4), ("BE01", 1)],
        },
    ],
    "20512345671": [
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("40192837", "RAUL MAMANI TURPO"),
            "items": [("TI01", 2), ("BE01", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("72910384", "ANA LUZ CHAMBI ROQUE"),
            "items": [("TI02", 1), ("TI03", 1), ("BE02", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("45019283", "JORGE COILA PACO"),
            "items": [("TI04", 2), ("TI05", 1), ("BE02", 3)],
        },
        {
            "tipo": "01",
            "serie": "F001",
            "cliente": ruc("20487654321", "DISTRIBUIDORA TITICACA SRL", "Jr. Lambayeque 145, Puno"),
            "items": [("TI01", 10), ("BE01", 10)],
            "observaciones": "Almuerzo de aniversario",
        },
    ],
    "20601234561": [
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("43019287", "MARTHA LAURA CONDORI"),
            "items": [("MA01", 6), ("MA04", 3)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("71028394", "DAVID SUCASACA VILCA"),
            "items": [("MA02", 2), ("MA03", 1), ("BE01", 2)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("40283917", "CECILIA MAMANI POMA"),
            "items": [("MA05", 2), ("MA01", 4)],
        },
        {
            "tipo": "03",
            "serie": "B001",
            "cliente": dni("72038491", "OSCAR CHOQUEHUANCA QUISPE"),
            "items": [("MA03", 3), ("MA04", 5), ("BE01", 4)],
        },
    ],
}


def armar_items(ruc_negocio: str, pedido: list[tuple[str, int]]) -> list[dict]:
    carta = CARTAS[ruc_negocio]
    items = []
    for codigo, cantidad in pedido:
        descripcion, unidad, precio = carta[codigo]
        items.append(
            {
                "codigo": codigo,
                "descripcion": descripcion,
                "unidad_medida": unidad,
                # Texto, nunca número JSON: un float aquí arrastra el error de
                # redondeo hasta el importe que SUNAT compara.
                "cantidad": str(cantidad),
                "precio_unitario": precio,
                "afectacion_igv": "10",
            }
        )
    return items


class Caja:
    """Una caja del negocio hablándole a MINAT por HTTP, como en la vida real."""

    def __init__(self, base: str, llave: str, tiempo_limite: float = 90.0) -> None:
        self.base = base.rstrip("/")
        self.http = httpx.Client(
            headers={"Authorization": f"Bearer {llave}"}, timeout=tiempo_limite
        )

    def emitir(self, cuerpo: dict) -> tuple[bool, dict]:
        respuesta = self.http.post(f"{self.base}/tributacion/enviar", json=cuerpo)
        try:
            datos = respuesta.json()
        except ValueError:
            datos = {"detail": respuesta.text[:300]}
        return respuesta.status_code == 200, datos

    def boletas_de_hoy(self) -> list[dict]:
        cuerpo = self.http.get(
            f"{self.base}/panel/comprobantes", params={"tipo": "03", "limite": 500}
        ).json()
        return [
            c
            for c in cuerpo["comprobantes"]
            if c["estado"] != "rechazado" and c["resumen_ticket"] is None
        ]

    def hoy(self) -> dict:
        return self.http.get(f"{self.base}/panel/hoy").json()

    def enviar_resumen(self, cuerpo: dict) -> tuple[bool, dict]:
        respuesta = self.http.post(f"{self.base}/tributacion/resumen", json=cuerpo)
        try:
            datos = respuesta.json()
        except ValueError:
            datos = {"detail": respuesta.text[:300]}
        return respuesta.status_code == 200, datos

    def consultar_ticket(self, ticket: str) -> dict:
        return self.http.get(f"{self.base}/tributacion/ticket/{ticket}").json()

    def cerrar(self) -> None:
        self.http.close()


def resumen_para(negocio: dict, boletas: list[dict]) -> dict:
    """Arma el resumen diario a partir de lo que el propio panel registró.

    Los totales no se recalculan: se reusan los que ya viajaron a SUNAT en
    cada boleta. Recalcularlos aquí sería una segunda fuente de verdad.
    """
    fecha = boletas[0]["fecha_emision"]
    return {
        # La ruta reemplaza el emisor por el del negocio autenticado; va
        # solo porque el modelo lo exige.
        "emisor": {
            "ruc": negocio["ruc"],
            "razon_social": negocio["nombre"],
            "direccion": negocio["direccion"],
            "ubigeo": negocio["ubigeo"],
            "departamento": negocio["departamento"],
            "provincia": negocio["provincia"],
            "distrito": negocio["distrito"],
        },
        "fecha_emision": fecha,
        "correlativo": 1,
        "lineas": [
            {
                "tipo": boleta["tipo"],
                "serie": boleta["comprobante"].split("-")[0],
                "numero": int(boleta["comprobante"].split("-")[1]),
                "cliente_tipo_documento": boleta["cliente"]["tipo_documento"],
                "cliente_numero_documento": boleta["cliente"]["numero_documento"],
                "importe_total": boleta["totales"]["importe_total"],
                "total_gravado": boleta["totales"]["gravado"],
                "total_exonerado": boleta["totales"]["exonerado"],
                "total_inafecto": boleta["totales"]["inafecto"],
                "total_gratuito": boleta["totales"]["gratuito"],
                "total_igv": boleta["totales"]["igv"],
            }
            for boleta in boletas
        ],
    }


def esperar_ticket(caja: Caja, ticket: str, intentos: int, espera: float) -> dict:
    """Consulta el ticket hasta que SUNAT lo resuelva o se agote la paciencia."""
    for intento in range(1, intentos + 1):
        estado = caja.consultar_ticket(ticket)
        if estado.get("listo"):
            return estado
        print(f"      ticket {ticket} en proceso ({intento}/{intentos})")
        time.sleep(espera)
    return {"ticket": ticket, "listo": False, "estado": "en_proceso"}


def main() -> None:
    analizador = argparse.ArgumentParser(description=__doc__)
    analizador.add_argument("--base-url", default=BASE_POR_DEFECTO)
    analizador.add_argument("--solo", default=None, help="RUC de un solo negocio")
    analizador.add_argument("--sin-resumen", action="store_true")
    analizador.add_argument("--intentos-ticket", type=int, default=6)
    analizador.add_argument("--espera-ticket", type=float, default=5.0)
    argumentos = analizador.parse_args()

    if not LLAVES.exists():
        raise SystemExit(
            f"No hay llaves en {LLAVES}. Corre antes: python -m scripts.cartera_de_prueba"
        )
    inventario = json.loads(LLAVES.read_text("utf-8"))

    from scripts.cartera_de_prueba import CARTERA

    fichas = {f["ruc"]: f for f in CARTERA}
    rucs = [argumentos.solo] if argumentos.solo else list(SERVICIO)

    conteo = {"aceptado": 0, "aceptado_con_observaciones": 0, "rechazado": 0, "fallido": 0}
    resumenes: list[tuple[str, dict]] = []

    for ruc_negocio in rucs:
        if ruc_negocio not in inventario:
            print(f"!! {ruc_negocio}: sin llave registrada, se omite")
            continue
        datos = inventario[ruc_negocio]
        ficha = fichas[ruc_negocio]
        caja = Caja(argumentos.base_url, datos["llave"])
        print(f"\n=== {datos['nombre']} ({ruc_negocio}) ===")

        try:
            for pedido in SERVICIO[ruc_negocio]:
                cuerpo = {
                    "tipo": pedido["tipo"],
                    "serie": pedido["serie"],
                    "cliente": pedido["cliente"],
                    "items": armar_items(ruc_negocio, pedido["items"]),
                }
                if pedido.get("observaciones"):
                    cuerpo["observaciones"] = pedido["observaciones"]

                inicio = time.perf_counter()
                bien, respuesta = caja.emitir(cuerpo)
                tardanza = time.perf_counter() - inicio

                if bien:
                    estado = respuesta["estado"]
                    conteo[estado] = conteo.get(estado, 0) + 1
                    aviso = ""
                    if respuesta.get("observaciones"):
                        aviso = f"  [{len(respuesta['observaciones'])} obs]"
                    print(f"  {respuesta['comprobante']:<20} {estado:<28} {tardanza:5.1f}s{aviso}")
                else:
                    detalle = respuesta.get("detail", respuesta)
                    if isinstance(detalle, dict) and detalle.get("estado") == "rechazado":
                        conteo["rechazado"] += 1
                        print(
                            f"  {detalle.get('comprobante', '?'):<20} RECHAZADO"
                            f" [{detalle.get('codigo')}] {str(detalle.get('mensaje'))[:70]}"
                        )
                    else:
                        conteo["fallido"] += 1
                        print(f"  FALLO: {str(detalle)[:160]}")

            dia = caja.hoy()
            print(f"  -> hoy: {dia['emitidos']} comprobantes, S/{dia['facturado']}")

            if not argumentos.sin_resumen:
                boletas = caja.boletas_de_hoy()
                if boletas:
                    negocio_para_resumen = {"ruc": ruc_negocio, "nombre": datos["nombre"], **ficha}
                    bien, respuesta = caja.enviar_resumen(
                        resumen_para(negocio_para_resumen, boletas)
                    )
                    if bien:
                        print(
                            f"  -> resumen {respuesta['resumen']}: ticket {respuesta['ticket']}"
                            f" ({respuesta['boletas_marcadas']} boletas)"
                        )
                        resumenes.append((ruc_negocio, respuesta))
                    else:
                        print(f"  -> resumen FALLO: {str(respuesta.get('detail'))[:160]}")
        finally:
            caja.cerrar()

    # Los tickets se consultan al final: SUNAT los procesa en cola, y
    # esperar cada uno en el momento alargaría el día sin motivo.
    if resumenes:
        print("\n=== cierre del dia: tickets del resumen ===")
        for ruc_negocio, envio in resumenes:
            caja = Caja(argumentos.base_url, inventario[ruc_negocio]["llave"])
            try:
                estado = esperar_ticket(
                    caja, envio["ticket"], argumentos.intentos_ticket, argumentos.espera_ticket
                )
                if estado.get("listo"):
                    print(
                        f"  {ruc_negocio}  {envio['resumen']}  {estado['estado']}"
                        f"  [{estado.get('codigo')}] {str(estado.get('descripcion'))[:60]}"
                        f"  ({estado.get('boletas_afectadas')} boletas)"
                    )
                else:
                    print(f"  {ruc_negocio}  {envio['resumen']}  sigue en proceso")
            finally:
                caja.cerrar()

    print("\n=== resultado ===")
    for estado, cantidad in conteo.items():
        if cantidad:
            print(f"  {estado:<30} {cantidad}")
    if conteo["fallido"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
