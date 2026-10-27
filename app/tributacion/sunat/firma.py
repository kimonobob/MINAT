"""Firma digital XAdES-BES del comprobante electrónico.

La firma va dentro de
`/Invoice/ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature`,
que es donde el Hito 3 dejó el contenedor vacío.

Es una firma *enveloped*: la referencia apunta al documento completo con
`URI=""` y una transformación `enveloped-signature` que excluye la propia
firma del cálculo. Las reglas de validación de SUNAT (30.07.2026) exigen
exactamente eso — el mensaje del ERROR 2090 dice que el URI "debe estar
vacío" para identificar todo el documento.

Puntos donde suelen morir las implementaciones peruanas, y cómo se
resuelven aquí:

1. **Canonicalización.** El digest se calcula sobre C14N 1.0
   (`REC-xml-c14n-20010315`), no sobre el texto del XML. Se usa lxml, que
   implementa esa versión; `xml.etree.canonicalize` de la stdlib es C14N
   2.0 y produce otros octetos.
2. **Qué se digiere.** La transformación enveloped excluye el elemento
   `ds:Signature`. Aquí se replica quitando la firma de una copia del
   árbol antes de canonicalizar, que es justo lo que hará el validador.
3. **Orden de operaciones.** El `DigestValue` se calcula y se escribe
   ANTES de canonicalizar `ds:SignedInfo`, porque vive dentro de él.
   `SignatureValue` y `KeyInfo` se agregan después y no alteran el digest.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509 import Certificate
from cryptography.x509.oid import NameOID
from lxml import etree

from app.tributacion.domain.tiempo import ZONA_HORARIA_PERU
from app.tributacion.sunat import catalogos as cat
from app.tributacion.sunat.xml_builder import ID_FIRMA

ALGORITMO_C14N = "http://www.w3.org/TR/2001/REC-xml-c14n-20010315"
ALGORITMO_ENVELOPED = "http://www.w3.org/2000/09/xmldsig#enveloped-signature"


@dataclass(frozen=True)
class Algoritmo:
    """Par de algoritmos (firma y digest) que se declara en el XML."""

    nombre: str
    uri_firma: str
    uri_digest: str

    def hash(self) -> hashes.HashAlgorithm:
        return {"sha1": hashes.SHA1, "sha256": hashes.SHA256}[self.nombre]()


SHA1 = Algoritmo(
    "sha1",
    "http://www.w3.org/2000/09/xmldsig#rsa-sha1",
    "http://www.w3.org/2000/09/xmldsig#sha1",
)
SHA256 = Algoritmo(
    "sha256",
    "http://www.w3.org/2001/04/xmldsig-more#rsa-sha256",
    "http://www.w3.org/2001/04/xmlenc#sha256",
)

# SHA-1 es el algoritmo del ejemplo oficial de SUNAT y el que usa el grueso
# del mercado peruano. Las reglas de validación no restringen el algoritmo:
# solo exigen que los atributos existan. Se deja SHA-256 disponible para
# probarlo contra beta en el Hito 5 y migrar si SUNAT lo acepta.
ALGORITMO_POR_DEFECTO = SHA1


class ErrorDeFirma(Exception):
    """Algo impide firmar: certificado ilegible, sin contenedor, etc."""


@dataclass(frozen=True)
class CertificadoDigital:
    """Certificado digital tributario y su llave privada.

    Nunca se construye con datos incrustados en el código: se carga desde
    un archivo .pfx/.p12 cuya ruta y contraseña vienen de configuración.
    """

    llave_privada: rsa.RSAPrivateKey
    certificado: Certificate

    @classmethod
    def desde_pfx(cls, ruta: str | Path, password: str | None) -> CertificadoDigital:
        camino = Path(ruta)
        if not camino.is_file():
            raise ErrorDeFirma(f"No se encuentra el certificado en {camino}")
        clave = password.encode("utf-8") if password else None
        try:
            llave, certificado, _ = pkcs12.load_key_and_certificates(camino.read_bytes(), clave)
        except Exception as error:
            raise ErrorDeFirma(
                f"No se pudo abrir el certificado {camino.name}: "
                "¿la contraseña es correcta y el archivo es .pfx/.p12?"
            ) from error
        if llave is None or certificado is None:
            raise ErrorDeFirma(f"El archivo {camino.name} no contiene llave privada y certificado")
        if not isinstance(llave, rsa.RSAPrivateKey):
            raise ErrorDeFirma("MINAT solo firma con llaves RSA")
        return cls(llave_privada=llave, certificado=certificado)

    @property
    def vence_el(self) -> date:
        """Último día en que este certificado puede firmar, en hora de Perú.

        Importa más de lo que parece: vencido, el negocio deja de poder
        emitir de un día para otro, y renovarlo toma días.

        La conversión a hora peruana no es un detalle. El certificado lleva
        su vencimiento en UTC, y entre las 19:00 y la medianoche de Perú la
        fecha UTC ya es la del día siguiente: leerla cruda haría que MINAT
        contara un día de más todas las noches.
        """
        return self.certificado.not_valid_after_utc.astimezone(ZONA_HORARIA_PERU).date()

    @property
    def titular(self) -> str:
        nombres = self.certificado.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        return nombres[0].value if nombres else ""

    @property
    def certificado_base64(self) -> str:
        """El certificado DER en base64, en una sola línea."""
        return base64.b64encode(self.certificado.public_bytes(serialization.Encoding.DER)).decode(
            "ascii"
        )


def _c14n(elemento: etree._Element) -> bytes:
    """Canonicaliza en C14N 1.0, que es lo que exige xmldsig."""
    return etree.tostring(elemento, method="c14n", exclusive=False, with_comments=False)


def _subelemento(padre: etree._Element, nombre: str, **atributos) -> etree._Element:
    hijo = etree.SubElement(padre, f"{{{cat.NS_DS}}}{nombre}")
    for clave, valor in atributos.items():
        hijo.set(clave, valor)
    return hijo


def firmar_xml(
    xml: str,
    certificado: CertificadoDigital,
    algoritmo: Algoritmo = ALGORITMO_POR_DEFECTO,
    id_firma: str = ID_FIRMA,
) -> str:
    """Devuelve el XML con la firma digital insertada.

    El documento de entrada debe traer el contenedor `ext:ExtensionContent`
    vacío tal como lo produce `xml_builder.generar_xml`.
    """
    documento = etree.fromstring(xml.encode("utf-8"))
    contenido = documento.find(f".//{{{cat.NS_EXT}}}ExtensionContent")
    if contenido is None:
        raise ErrorDeFirma(
            "El XML no tiene ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent"
        )
    if len(contenido) > 0:
        raise ErrorDeFirma("El comprobante ya está firmado")

    firma = etree.SubElement(contenido, f"{{{cat.NS_DS}}}Signature")
    firma.set("Id", id_firma)

    info = _subelemento(firma, "SignedInfo")
    _subelemento(info, "CanonicalizationMethod", Algorithm=ALGORITMO_C14N)
    _subelemento(info, "SignatureMethod", Algorithm=algoritmo.uri_firma)

    referencia = _subelemento(info, "Reference", URI="")
    transformaciones = _subelemento(referencia, "Transforms")
    _subelemento(transformaciones, "Transform", Algorithm=ALGORITMO_ENVELOPED)
    _subelemento(referencia, "DigestMethod", Algorithm=algoritmo.uri_digest)
    valor_digest = _subelemento(referencia, "DigestValue")

    valor_digest.text = _digerir_documento(documento, algoritmo)

    valor_firma = _subelemento(firma, "SignatureValue")
    valor_firma.text = base64.b64encode(
        certificado.llave_privada.sign(_c14n(info), padding.PKCS1v15(), algoritmo.hash())
    ).decode("ascii")

    clave = _subelemento(firma, "KeyInfo")
    datos = _subelemento(clave, "X509Data")
    _subelemento(datos, "X509Certificate").text = certificado.certificado_base64

    cuerpo = etree.tostring(documento, encoding="unicode")
    return f'<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n{cuerpo}\n'


def _digerir_documento(documento: etree._Element, algoritmo: Algoritmo) -> str:
    """Digest del documento SIN la firma, que es lo que exige enveloped.

    Se trabaja sobre una copia para no mutar el árbol real: al validador le
    llega el documento completo y es él quien aparta la firma.
    """
    copia = etree.fromstring(etree.tostring(documento))
    firma = copia.find(f".//{{{cat.NS_DS}}}Signature")
    if firma is not None:
        firma.getparent().remove(firma)
    resumen = hashes.Hash(algoritmo.hash())
    resumen.update(_c14n(copia))
    return base64.b64encode(resumen.finalize()).decode("ascii")


def verificar_firma(xml: str | bytes) -> bool:
    """Comprueba digest y firma usando el certificado incrustado en el XML.

    Reproduce lo que hará SUNAT: recalcula el digest del documento sin la
    firma y valida SignatureValue contra la llave pública del certificado.
    Sirve para probar el firmador sin depender de la red.

    Acepta los bytes tal como quedaron en el disco (ISO-8859-1, con su
    declaración): es como se verifica que un XML guardado no se tocó.
    Pasarlos por texto y volver a UTF-8 cambiaría las tildes y daría un
    falso "alterado".
    """
    documento = etree.fromstring(xml if isinstance(xml, bytes) else xml.encode("utf-8"))
    firma = documento.find(f".//{{{cat.NS_DS}}}Signature")
    if firma is None:
        raise ErrorDeFirma("El XML no está firmado")

    info = firma.find(f"{{{cat.NS_DS}}}SignedInfo")
    uri_digest = info.find(f".//{{{cat.NS_DS}}}DigestMethod").get("Algorithm")
    uri_firma = info.find(f"{{{cat.NS_DS}}}SignatureMethod").get("Algorithm")
    algoritmo = next(
        (a for a in (SHA1, SHA256) if a.uri_digest == uri_digest and a.uri_firma == uri_firma),
        None,
    )
    if algoritmo is None:
        raise ErrorDeFirma(f"Algoritmo de firma no soportado: {uri_firma}")

    esperado = info.find(f".//{{{cat.NS_DS}}}DigestValue").text
    if _digerir_documento(documento, algoritmo) != esperado:
        return False

    certificado = _cargar_certificado_incrustado(firma)
    valor = base64.b64decode(firma.find(f"{{{cat.NS_DS}}}SignatureValue").text)
    try:
        certificado.public_key().verify(valor, _c14n(info), padding.PKCS1v15(), algoritmo.hash())
    except Exception:
        return False
    return True


def _cargar_certificado_incrustado(firma: etree._Element) -> Certificate:
    from cryptography.x509 import load_der_x509_certificate

    texto = firma.find(f".//{{{cat.NS_DS}}}X509Certificate").text or ""
    return load_der_x509_certificate(base64.b64decode(texto))


__all__ = [
    "ALGORITMO_POR_DEFECTO",
    "SHA1",
    "SHA256",
    "Algoritmo",
    "CertificadoDigital",
    "ErrorDeFirma",
    "firmar_xml",
    "verificar_firma",
]
