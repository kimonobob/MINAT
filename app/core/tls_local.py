"""Un certificado propio para servir HTTPS en la red del local.

Las tablets del mozo y la caja entran a MINAT por wifi. Por HTTP, la
contraseña, la cookie de sesión y la llave de la caja viajan en claro: en un
wifi compartido o con un equipo comprometido, cualquiera las lee. Ningún
certificado público sirve acá (una IP privada no tiene dominio), así que
cada instalación crea el suyo:

- una **autoridad propia** (`ca.pem`), que dura diez años. Es lo que se
  instala UNA vez en cada tablet para que confíe;
- un **certificado del servidor** firmado por ella, para las IP y el nombre
  de este equipo. Se rehace solo si cambia la IP (el router la reasigna) o
  le falta poco para vencer, y las tablets no se enteran: siguen confiando
  en la autoridad.

Las llaves privadas se guardan cifradas con la llave maestra cuando la hay.
No viajan en el respaldo: una instalación restaurada en otra PC crea su
propia autoridad, y las tablets la vuelven a instalar.
"""

from __future__ import annotations

import ipaddress
import os
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from app.core.config import settings
from app.core.red import ip_de_la_red

CA = "ca.pem"
CA_LLAVE = "ca-llave.pem"
SERVIDOR = "servidor.pem"
SERVIDOR_LLAVE = "servidor-llave.pem"

DIAS_CA = 3650
# Las autoridades privadas no tienen el tope de 398 días de las públicas.
DIAS_SERVIDOR = 825
RENOVAR_ANTES = timedelta(days=30)


def carpeta() -> Path:
    """Junto a la base, en los datos de esta instalación: nunca en el respaldo."""
    return Path("data") / "tls"


def frase() -> bytes | None:
    """Con qué se cifran las llaves privadas: la llave maestra, si hay."""
    llave = settings.MINAT_LLAVE_MAESTRA.strip()
    return llave.encode("utf-8") if llave else None


def asegurar(
    destino: Path | None = None,
    *,
    ips: list[str] | None = None,
    nombres: list[str] | None = None,
) -> tuple[Path, Path]:
    """Deja listo el certificado del servidor y devuelve (certificado, llave).

    Crea la autoridad la primera vez y la reutiliza después. El certificado
    del servidor se rehace solo si no cubre las direcciones de hoy o le
    queda menos de un mes.
    """
    destino = destino or carpeta()
    destino.mkdir(parents=True, exist_ok=True)
    ca_cert, ca_llave = _autoridad(destino)

    ips = sorted(set(ips if ips is not None else direcciones_del_equipo()) | {"127.0.0.1"})
    nombres = sorted(
        set(nombres if nombres is not None else [socket.gethostname()]) | {"localhost"}
    )

    certificado, llave = destino / SERVIDOR, destino / SERVIDOR_LLAVE
    if not _sirve(certificado, llave, ca_cert, ips, nombres):
        _emitir_servidor(certificado, llave, ca_cert, ca_llave, ips, nombres)
    return certificado, llave


def certificado_de_la_autoridad(destino: Path | None = None) -> bytes | None:
    """El `ca.pem` para instalar en las tablets, o None si todavía no existe."""
    ruta = (destino or carpeta()) / CA
    return ruta.read_bytes() if ruta.is_file() else None


def direcciones_del_equipo() -> list[str]:
    """Las IPv4 de este equipo en la red, sin la de loopback."""
    encontradas = set()
    principal = ip_de_la_red()
    if principal:
        encontradas.add(principal)
    try:
        for *_, (ip, *_resto) in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            if not ip.startswith("127."):
                encontradas.add(ip)
    except OSError:
        pass
    return sorted(encontradas)


# --- la autoridad ----------------------------------------------------------


def _autoridad(destino: Path) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    ruta, ruta_llave = destino / CA, destino / CA_LLAVE
    if ruta.is_file() and ruta_llave.is_file():
        try:
            certificado = x509.load_pem_x509_certificate(ruta.read_bytes())
            llave = serialization.load_pem_private_key(ruta_llave.read_bytes(), password=frase())
            if certificado.not_valid_after_utc - _ahora() > RENOVAR_ANTES and isinstance(
                llave, ec.EllipticCurvePrivateKey
            ):
                return certificado, llave
        except (ValueError, TypeError):
            # La llave maestra cambió o el archivo se dañó: se crea otra
            # autoridad. Las tablets la vuelven a instalar; nada se pierde.
            pass

    llave = ec.generate_private_key(ec.SECP256R1())
    nombre = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "MINAT"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"MINAT local {socket.gethostname()}"[:64]),
        ]
    )
    ahora = _ahora()
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nombre)
        .issuer_name(nombre)
        .public_key(llave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - timedelta(minutes=5))
        .not_valid_after(ahora + timedelta(days=DIAS_CA))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(llave.public_key()), critical=False
        )
        .sign(llave, hashes.SHA256())
    )
    _escribir(ruta_llave, _llave_pem(llave))
    _escribir(ruta, certificado.public_bytes(serialization.Encoding.PEM))
    # La autoridad cambió: el certificado del servidor viejo ya no la nombra.
    (destino / SERVIDOR).unlink(missing_ok=True)
    return certificado, llave


# --- el servidor -----------------------------------------------------------


def _sirve(
    ruta: Path,
    ruta_llave: Path,
    ca: x509.Certificate,
    ips: list[str],
    nombres: list[str],
) -> bool:
    if not (ruta.is_file() and ruta_llave.is_file()):
        return False
    try:
        certificado = x509.load_pem_x509_certificate(ruta.read_bytes())
        serialization.load_pem_private_key(ruta_llave.read_bytes(), password=frase())
    except (ValueError, TypeError):
        return False
    if certificado.issuer != ca.subject:
        return False
    if certificado.not_valid_after_utc - _ahora() < RENOVAR_ANTES:
        return False
    try:
        alternativos = certificado.extensions.get_extension_for_class(
            x509.SubjectAlternativeName
        ).value
    except x509.ExtensionNotFound:
        return False
    cubiertas = {str(ip) for ip in alternativos.get_values_for_type(x509.IPAddress)}
    cubiertos = set(alternativos.get_values_for_type(x509.DNSName))
    return set(ips) <= cubiertas and set(nombres) <= cubiertos


def _emitir_servidor(
    ruta: Path,
    ruta_llave: Path,
    ca: x509.Certificate,
    ca_llave: ec.EllipticCurvePrivateKey,
    ips: list[str],
    nombres: list[str],
) -> None:
    llave = ec.generate_private_key(ec.SECP256R1())
    ahora = _ahora()
    alternativos = [x509.DNSName(n) for n in nombres] + [
        x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips
    ]
    certificado = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nombres[0][:64])]))
        .issuer_name(ca.subject)
        .public_key(llave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(ahora - timedelta(minutes=5))
        .not_valid_after(ahora + timedelta(days=DIAS_SERVIDOR))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName(alternativos), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_llave.public_key()),
            critical=False,
        )
        .sign(ca_llave, hashes.SHA256())
    )
    _escribir(ruta_llave, _llave_pem(llave))
    _escribir(ruta, certificado.public_bytes(serialization.Encoding.PEM))


# --- piezas ----------------------------------------------------------------


def _llave_pem(llave: ec.EllipticCurvePrivateKey) -> bytes:
    secreto = frase()
    cifrado = (
        serialization.BestAvailableEncryption(secreto) if secreto else serialization.NoEncryption()
    )
    return llave.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, cifrado
    )


def _escribir(ruta: Path, contenido: bytes) -> None:
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_bytes(contenido)
    os.replace(temporal, ruta)


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


__all__ = [
    "asegurar",
    "carpeta",
    "certificado_de_la_autoridad",
    "direcciones_del_equipo",
    "frase",
]
