"""La licencia que dice si un negocio puede emitir, y hasta cuándo.

El modelo de negocio de MINAT es una mensualidad por local. Pero MINAT se
instala en la máquina del local y trabaja sin internet, así que no hay un
servidor que diga "este pagó, este no" en el momento. La palanca de cobro
tiene que viajar DENTRO del programa y funcionar offline.

La solución es una **licencia firmada**: un código que dice "el RUC tal
puede emitir hasta tal fecha", firmado con una clave que solo tiene MINAT
-el proveedor, tú-. El programa la verifica con la clave pública que trae
adentro; nadie puede fabricar una falsa porque no tiene la clave privada, y
reinstalar no sirve de nada porque una instalación limpia tampoco la tiene.

Cada mes que el local paga, se le genera una licencia nueva con fecha más
adelante (`scripts/generar_licencia.py`) y se le pasa el código; lo pega en
MINAT y sigue emitiendo. Si no paga, no se le renueva: la licencia vence
sola y **el bloqueo es suave** -deja de emitir comprobantes nuevos, pero
sigue viendo y exportando lo suyo-.

Lo que esto NO pretende: frenar a un experto decidido. Alguien podría
atrasar el reloj de la PC para estirar una licencia vencida... pero eso le
rompe las fechas de emisión ante SUNAT, que es justo lo que vino a evitar.
Para el caso real -un local que no paga a fin de mes- es más que suficiente.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import date

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# La clave PÚBLICA con la que se verifican las licencias. Su pareja privada
# vive solo en la máquina del proveedor (fuera del repo y del .exe): es lo
# que impide que alguien se fabrique una licencia. Cambiarla invalida todas
# las licencias emitidas, así que no se toca salvo que se rote el par.
CLAVE_PUBLICA_B64 = "DYXOnDeWwNaRvzxpQ0JjF66fAsTnGwMnIdXNg2nkbuE="

# Etiqueta al inicio del código, para reconocerlo y versionar el formato.
PREFIJO = "MINATLIC1"

# Días de gracia tras el vencimiento antes de cortar la emisión. Un pago que
# entra un día tarde no debería dejar al local sin facturar a mediodía.
GRACIA_DIAS = 5


class ErrorDeLicencia(Exception):
    """El código de licencia no es válido, es de otro RUC, o no abre."""


@dataclass(frozen=True)
class Licencia:
    """Una licencia ya verificada: de quién es y hasta cuándo vale."""

    ruc: str
    hasta: date
    emitido: date | None = None
    plan: str | None = None


def _b64d(texto: str) -> bytes:
    # base64 url-safe sin relleno, como se genera el token.
    faltan = (-len(texto)) % 4
    return base64.urlsafe_b64decode(texto + "=" * faltan)


def _clave_publica() -> Ed25519PublicKey:
    return Ed25519PublicKey.from_public_bytes(base64.b64decode(CLAVE_PUBLICA_B64))


def generar_token(ruc: str, hasta: date, plan: str = "mensual") -> str:
    """Arma y firma una licencia. Requiere la llave privada (máquina maestra).

    Igual que la activación, vive acá para que el panel maestro genere la
    licencia desde la consola, no solo desde la línea de comandos.
    """
    import json

    from app.core import firma

    carga = json.dumps(
        {
            "ruc": ruc.strip(),
            "hasta": hasta.isoformat(),
            "emitido": date.today().isoformat(),
            "plan": plan,
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return f"{PREFIJO}.{base64.urlsafe_b64encode(carga).decode().rstrip('=')}.{firma.firmar(carga)}"


def verificar_firma(datos: bytes, firma_b64: str) -> bool:
    """¿Estos bytes los firmó MINAT? Verificación Ed25519 genérica.

    La usa el actualizador para confiar en un paquete: sirve la misma clave
    que valida las licencias. Los contenidos son distintos (una licencia
    habla de RUC y fecha; un manifiesto de versión y archivos), así que uno
    no se puede hacer pasar por el otro.
    """
    try:
        _clave_publica().verify(_b64d(firma_b64), datos)
        return True
    except (InvalidSignature, ValueError):
        return False


def verificar_token(token: str, ruc: str | None = None) -> Licencia:
    """Abre y valida un código de licencia. Falla si algo no cuadra.

    Comprueba la firma (que la emitió MINAT), el formato, y -si se pasa un
    `ruc`- que la licencia sea de ESE negocio y no de otro. No juzga la
    fecha: de eso se encarga `estado_de`, que sabe qué día es hoy.
    """
    partes = (token or "").strip().split(".")
    if len(partes) != 3 or partes[0] != PREFIJO:
        raise ErrorDeLicencia("El código de licencia no tiene el formato esperado.")
    _, carga_b64, firma_b64 = partes
    try:
        carga = _b64d(carga_b64)
        firma = _b64d(firma_b64)
    except (ValueError, base64.binascii.Error) as error:
        raise ErrorDeLicencia("El código de licencia está dañado.") from error

    try:
        _clave_publica().verify(firma, carga)
    except InvalidSignature as error:
        raise ErrorDeLicencia(
            "La firma de la licencia no es válida. ¿La copiaste completa?"
        ) from error

    try:
        datos = json.loads(carga.decode("utf-8"))
        licencia = Licencia(
            ruc=str(datos["ruc"]),
            hasta=date.fromisoformat(datos["hasta"]),
            emitido=date.fromisoformat(datos["emitido"]) if datos.get("emitido") else None,
            plan=datos.get("plan"),
        )
    except (KeyError, ValueError) as error:
        raise ErrorDeLicencia("La licencia no trae los datos esperados.") from error

    if ruc is not None and licencia.ruc != ruc:
        raise ErrorDeLicencia(
            f"Esta licencia es del RUC {licencia.ruc}, no de este negocio ({ruc})."
        )
    return licencia


def estado_de(negocio, hoy: date | None = None) -> dict:
    """En qué situación está la licencia de un negocio, listo para mostrar.

    `estado` es uno de: `al_dia`, `en_gracia`, `vencida`, `sin_licencia`.
    `puede_emitir` resume lo único que decide el bloqueo suave.
    """
    jornada = hoy or date.today()
    hasta = getattr(negocio, "licencia_hasta", None)
    if hasta is None:
        return {
            "estado": "sin_licencia",
            "hasta": None,
            "dias_restantes": None,
            "puede_emitir": False,
        }
    restantes = (hasta - jornada).days
    if restantes >= 0:
        estado = "al_dia"
    elif restantes >= -GRACIA_DIAS:
        estado = "en_gracia"
    else:
        estado = "vencida"
    return {
        "estado": estado,
        "hasta": hasta.isoformat(),
        "dias_restantes": restantes,
        "puede_emitir": estado in ("al_dia", "en_gracia"),
    }


def puede_emitir(negocio, hoy: date | None = None) -> bool:
    """¿La licencia del negocio le permite emitir hoy? (con gracia incluida)."""
    return estado_de(negocio, hoy)["puede_emitir"]


__all__ = [
    "CLAVE_PUBLICA_B64",
    "GRACIA_DIAS",
    "ErrorDeLicencia",
    "Licencia",
    "estado_de",
    "puede_emitir",
    "verificar_token",
]
