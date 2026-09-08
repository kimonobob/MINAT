"""El segundo factor: un código que cambia cada 30 segundos.

Una contraseña se puede adivinar, filtrar o pescar con una página falsa. El
código del teléfono no viaja con ella: quien se lleve la contraseña sigue
afuera. Para una consola que guarda los certificados de veinte
contribuyentes, este es el escalón de seguridad que más mueve la aguja —
más que cualquier cambio de algoritmo de hash.

Es TOTP puro (RFC 6238), el mismo que esperan Google Authenticator, Authy,
1Password o Aegis. **Todo con la biblioteca estándar**: hmac, struct,
base64 y el reloj. Sin dependencias, sin servicio de terceros, sin nada que
se caiga — el teléfono y el servidor calculan el mismo número cada uno por
su lado, y solo tienen que estar de acuerdo en la hora.

Dos decisiones que importan:

- **Se acepta el paso anterior y el siguiente** (±30 s). Los relojes de un
  teléfono y un VPS nunca están perfectamente sincronizados, y sin esa
  tolerancia el 2FA "falla a veces", que es como los usuarios lo apagan.

- **Un código aceptado no se acepta dos veces.** Se guarda el paso del
  último código usado y solo valen pasos posteriores. Sin esto, quien mire
  por encima del hombro tiene 30 segundos para reutilizarlo.

El secreto se guarda cifrado con la llave maestra, como las contraseñas de
los certificados: la base sola no alcanza para generar códigos.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import secrets
import struct
import time
from dataclasses import dataclass

import segno

# RFC 6238 con los parámetros que usan todas las apps: SHA-1, 6 dígitos,
# pasos de 30 segundos. SHA-1 está bien acá — no se firma nada con él, solo
# se deriva un código corto, y cambiarlo rompería la mitad de las apps.
DIGITOS = 6
SEGUNDOS_POR_PASO = 30
BYTES_SECRETO = 20
TOLERANCIA_PASOS = 1

EMISOR = "MINAT"


def generar_secreto() -> str:
    """Un secreto nuevo, en base32 sin relleno: como lo esperan las apps."""
    return base64.b32encode(secrets.token_bytes(BYTES_SECRETO)).decode("ascii").rstrip("=")


def paso_actual(ahora: float | None = None) -> int:
    """En qué paso de 30 segundos estamos. Época UTC: la zona no juega."""
    return int((ahora if ahora is not None else time.time()) // SEGUNDOS_POR_PASO)


def codigo_de(secreto: str, paso: int) -> str:
    """El código de seis dígitos de ese paso. RFC 4226, al pie de la letra."""
    # El base32 vuelve con su relleno: las apps lo quitan, nosotros también.
    faltan = -len(secreto) % 8
    clave = base64.b32decode(secreto.upper() + "=" * faltan)
    resumen = hmac.new(clave, struct.pack(">Q", paso), hashlib.sha1).digest()
    corrimiento = resumen[-1] & 0x0F
    numero = int.from_bytes(resumen[corrimiento : corrimiento + 4], "big") & 0x7FFFFFFF
    return f"{numero % 10**DIGITOS:0{DIGITOS}d}"


def verificar(
    secreto: str,
    codigo: str,
    *,
    ultimo_paso_usado: int = 0,
    ahora: float | None = None,
) -> int | None:
    """Devuelve el paso que validó el código, o None si no vale.

    Devuelve el paso —y no un booleano— para que quien llama lo guarde:
    es lo que impide que el mismo código entre dos veces.
    """
    limpio = "".join((codigo or "").split())
    if len(limpio) != DIGITOS or not limpio.isdigit():
        return None

    centro = paso_actual(ahora)
    for paso in range(centro - TOLERANCIA_PASOS, centro + TOLERANCIA_PASOS + 1):
        if paso <= ultimo_paso_usado:
            # Ya se usó un código de este paso o de uno posterior: aceptar
            # este sería aceptar una repetición.
            continue
        if hmac.compare_digest(codigo_de(secreto, paso), limpio):
            return paso
    return None


@dataclass(frozen=True)
class Alta2FA:
    """Lo que necesita la pantalla para enrolar un teléfono."""

    secreto: str
    uri: str
    qr_svg_data: str


def preparar(correo: str) -> Alta2FA:
    """Secreto nuevo con su QR, listo para escanear.

    El URI es el formato `otpauth://` que entienden todas las apps. El
    secreto también se muestra en texto: hay quien no puede escanear —el
    teléfono es el mismo aparato donde está mirando la pantalla— y lo
    escribe a mano.
    """
    secreto = generar_secreto()
    uri = (
        f"otpauth://totp/{EMISOR}:{correo}"
        f"?secret={secreto}&issuer={EMISOR}"
        f"&algorithm=SHA1&digits={DIGITOS}&period={SEGUNDOS_POR_PASO}"
    )
    bufer = io.BytesIO()
    segno.make(uri, error="m").save(
        bufer, kind="svg", scale=4, border=2, xmldecl=False, dark="#06110E"
    )
    qr = "data:image/svg+xml;base64," + base64.b64encode(bufer.getvalue()).decode("ascii")
    return Alta2FA(secreto=secreto, uri=uri, qr_svg_data=qr)


__all__ = [
    "DIGITOS",
    "Alta2FA",
    "codigo_de",
    "generar_secreto",
    "paso_actual",
    "preparar",
    "verificar",
]
