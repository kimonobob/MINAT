"""Genera un certificado digital autofirmado para desarrollo.

NO sirve para emitir en producción: SUNAT solo acepta certificados emitidos
por una entidad de certificación acreditada. Sirve para desarrollar y probar
toda la cadena de firma sin comprar nada, y para el ambiente beta.

Uso:

    python -m scripts.certificado_pruebas --ruc 20123456789

Deja el archivo en `storage/certificates/`, que está excluido de git.
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

CARPETA_POR_DEFECTO = Path(__file__).resolve().parent.parent / "storage" / "certificates"


def crear_certificado_autofirmado(
    ruc: str,
    razon_social: str = "CERTIFICADO DE PRUEBAS MINAT",
    password: str | None = "minat",
    dias_vigencia: int = 365,
    tamano_llave: int = 2048,
) -> bytes:
    """Devuelve los bytes de un .pfx autofirmado listo para firmar XML."""
    llave = rsa.generate_private_key(public_exponent=65537, key_size=tamano_llave)

    nombre = x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "PE"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, razon_social),
            # Los certificados tributarios peruanos llevan el RUC en la OU.
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, ruc),
            x509.NameAttribute(NameOID.COMMON_NAME, razon_social),
        ]
    )
    ahora = dt.datetime.now(dt.timezone.utc)
    # Con `dias_vigencia` negativo sale un certificado YA VENCIDO. Sirve para
    # probar que MINAT lo rechaza: sin esto habría que esperar un año, o
    # confiar en que esa rama funciona porque sí. La emisión se corre hacia
    # atrás lo necesario, porque un certificado no puede vencer antes de
    # haber sido emitido.
    emitido = ahora - dt.timedelta(minutes=5)
    vence = ahora + dt.timedelta(days=dias_vigencia)
    if vence <= emitido:
        emitido = vence - dt.timedelta(days=1)
    certificado = (
        x509.CertificateBuilder()
        .subject_name(nombre)
        .issuer_name(nombre)
        .public_key(llave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(emitido)
        .not_valid_after(vence)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=True,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(llave, hashes.SHA256())
    )

    cifrado = (
        serialization.BestAvailableEncryption(password.encode("utf-8"))
        if password
        else serialization.NoEncryption()
    )
    return pkcs12.serialize_key_and_certificates(
        name=b"MINAT pruebas",
        key=llave,
        cert=certificado,
        cas=None,
        encryption_algorithm=cifrado,
    )


def main() -> None:
    analizador = argparse.ArgumentParser(description=__doc__)
    analizador.add_argument("--ruc", required=True, help="RUC del emisor de pruebas")
    analizador.add_argument("--razon-social", default="CERTIFICADO DE PRUEBAS MINAT")
    analizador.add_argument("--password", default="minat")
    analizador.add_argument("--dias", type=int, default=365)
    analizador.add_argument(
        "--destino",
        type=Path,
        default=CARPETA_POR_DEFECTO / "pruebas.pfx",
        help="Ruta del .pfx a escribir",
    )
    args = analizador.parse_args()

    args.destino.parent.mkdir(parents=True, exist_ok=True)
    args.destino.write_bytes(
        crear_certificado_autofirmado(
            ruc=args.ruc,
            razon_social=args.razon_social,
            password=args.password,
            dias_vigencia=args.dias,
        )
    )
    print(f"Certificado de PRUEBAS escrito en {args.destino}")
    print("NO sirve para produccion: SUNAT exige una entidad certificadora acreditada.")
    print("\nAgrega esto a tu .env:")
    print(f"  CERTIFICATE_PATH={args.destino}")
    print(f"  CERTIFICATE_PASSWORD={args.password}")


if __name__ == "__main__":
    main()
