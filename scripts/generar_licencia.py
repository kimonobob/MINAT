"""Genera un código de licencia firmado para un negocio. SOLO para ti.

Esto vive del lado del proveedor -tu máquina- porque usa la clave PRIVADA
que firma las licencias, la que nunca sale de aquí. Cada mes que un local
paga, corres esto con su RUC y le pasas el código que sale; el dueño lo
pega en MINAT (ficha del negocio -> Licencia) y sigue emitiendo.

Uso:
    python -m scripts.generar_licencia --ruc 20131312955 --meses 1
    python -m scripts.generar_licencia --ruc 20131312955 --hasta 2026-12-31

La clave privada se busca en `secretos-licencias/clave-privada.pem`. Si no
existe, créala una vez con:
    python -m scripts.generar_llave_licencias
"""

from __future__ import annotations

import argparse
import base64
import json
from datetime import date, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization

CLAVE_PRIVADA = Path("secretos-licencias/clave-privada.pem")


def _b64(datos: bytes) -> str:
    return base64.urlsafe_b64encode(datos).decode().rstrip("=")


def _sumar_meses(desde: date, meses: int) -> date:
    # Aproximación pensada para mensualidades: 30 días por mes. Suficiente y
    # predecible; nadie discute un día arriba o abajo en una suscripción.
    return desde + timedelta(days=30 * meses)


def generar(ruc: str, hasta: date, plan: str = "mensual") -> str:
    if not CLAVE_PRIVADA.exists():
        raise SystemExit(
            f"No encuentro la clave privada en {CLAVE_PRIVADA}. "
            "Créala con: python -m scripts.generar_llave_licencias"
        )
    privada = serialization.load_pem_private_key(CLAVE_PRIVADA.read_bytes(), password=None)
    carga = json.dumps(
        {"ruc": ruc, "hasta": hasta.isoformat(), "emitido": date.today().isoformat(), "plan": plan},
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    firma = privada.sign(carga)
    return f"MINATLIC1.{_b64(carga)}.{_b64(firma)}"


def main() -> None:
    p = argparse.ArgumentParser(description="Genera una licencia firmada de MINAT.")
    p.add_argument("--ruc", required=True, help="RUC del negocio (11 dígitos)")
    p.add_argument("--meses", type=int, default=1, help="Meses de vigencia desde hoy (def. 1)")
    p.add_argument("--hasta", help="Fecha de vencimiento exacta AAAA-MM-DD (pisa a --meses)")
    p.add_argument("--plan", default="mensual", help="Nombre del plan (informativo)")
    args = p.parse_args()

    hasta = date.fromisoformat(args.hasta) if args.hasta else _sumar_meses(date.today(), args.meses)
    token = generar(args.ruc.strip(), hasta, args.plan)

    print()
    print(f"  Licencia para RUC {args.ruc}  ·  válida hasta {hasta.isoformat()}")
    print("  Pásale este código al negocio (lo pega en MINAT):")
    print()
    print(token)
    print()


if __name__ == "__main__":
    main()
