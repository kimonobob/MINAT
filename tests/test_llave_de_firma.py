"""La llave que firma licencias y actualizaciones se puede mover y cifrar.

Hasta la auditoría de MINAT 1.0 vivía sin frase en una carpeta sincronizada
con OneDrive, y no se podía hacer otra cosa: cada script la buscaba en una
ruta fija y la abría sin frase. Estas pruebas usan una llave generada al
vuelo; nunca la real.
"""

import base64
from datetime import date

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.core import firma
from app.core.config import settings

FRASE = "una frase larga solo para esta prueba"


def _guardar(ruta, llave, frase=None):
    cifrado = (
        serialization.BestAvailableEncryption(frase.encode())
        if frase
        else serialization.NoEncryption()
    )
    ruta.write_bytes(
        llave.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, cifrado)
    )
    return ruta


@pytest.fixture
def llave_movida(tmp_path, monkeypatch):
    """Una llave cifrada fuera de la carpeta por defecto, como se recomienda."""
    llave = Ed25519PrivateKey.generate()
    carpeta = tmp_path / "fuera-de-onedrive"
    carpeta.mkdir()
    ruta = _guardar(carpeta / "firma.pem", llave, FRASE)
    monkeypatch.setattr(settings, "MINAT_LLAVE_FIRMA", str(ruta))
    monkeypatch.setattr(settings, "MINAT_FRASE_FIRMA", FRASE)
    return llave


def _verifica(llave, carga: bytes, firma_b64: str) -> bool:
    firma_cruda = base64.urlsafe_b64decode(firma_b64 + "=" * (-len(firma_b64) % 4))
    llave.public_key().verify(firma_cruda, carga)
    return True


def test_una_llave_cifrada_firma_con_su_frase(llave_movida):
    assert _verifica(llave_movida, b"licencia", firma.firmar(b"licencia"))


def test_sin_la_frase_avisa_claro(llave_movida, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_FRASE_FIRMA", "")

    with pytest.raises(RuntimeError, match="falta MINAT_FRASE_FIRMA"):
        firma.firmar(b"licencia")


def test_una_frase_equivocada_no_abre(llave_movida, monkeypatch):
    monkeypatch.setattr(settings, "MINAT_FRASE_FIRMA", "otra frase")

    with pytest.raises(RuntimeError, match="no abre"):
        firma.firmar(b"licencia")


def test_una_frase_para_una_llave_sin_cifrar_avisa(tmp_path, monkeypatch):
    ruta = _guardar(tmp_path / "plana.pem", Ed25519PrivateKey.generate())
    monkeypatch.setattr(settings, "MINAT_LLAVE_FIRMA", str(ruta))
    monkeypatch.setattr(settings, "MINAT_FRASE_FIRMA", FRASE)

    with pytest.raises(RuntimeError, match="no está cifrada"):
        firma.firmar(b"licencia")


def test_el_script_de_licencias_usa_la_llave_movida(llave_movida):
    """Antes buscaba solo secretos-licencias/clave-privada.pem, sin frase."""
    from scripts.generar_licencia import generar

    codigo = generar("20123456789", date(2026, 12, 31))

    _, carga_b64, firma_b64 = codigo.split(".")
    carga = base64.urlsafe_b64decode(carga_b64 + "=" * (-len(carga_b64) % 4))
    assert _verifica(llave_movida, carga, firma_b64)
