"""El actualizador OTA: versiones, firma del manifiesto y swap de interfaz.

Lo que NO se prueba acá es la bajada real desde GitHub -eso necesita el
repo publicado-; se prueba todo lo demás, que es donde están las decisiones
que importan: que una versión nueva se reconozca, que un manifiesto sin la
firma de MINAT se rechace, y que aplicar la interfaz reemplace los archivos
sin perder los datos del local.
"""

import base64
import io
import json
import zipfile
from pathlib import Path

import pytest

from app.core import actualizacion as act

CLAVE_PRIVADA = Path("secretos-licencias/clave-privada.pem")
sin_clave = pytest.mark.skipif(
    not CLAVE_PRIVADA.exists(),
    reason="sin la clave privada no se pueden firmar manifiestos de prueba",
)


def _firmar_manifiesto(datos: dict) -> bytes:
    from cryptography.hazmat.primitives import serialization

    privada = serialization.load_pem_private_key(CLAVE_PRIVADA.read_bytes(), password=None)
    payload = json.dumps(datos, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    sobre = {
        "payload": base64.urlsafe_b64encode(payload).decode().rstrip("="),
        "firma": base64.urlsafe_b64encode(privada.sign(payload)).decode().rstrip("="),
    }
    return json.dumps(sobre).encode("utf-8")


# --- versiones -------------------------------------------------------------


def test_reconoce_una_version_mas_nueva():
    assert act.hay_mas_nueva("0.3.0", "0.4.0") is True
    assert act.hay_mas_nueva("0.3.0", "0.3.1") is True
    assert act.hay_mas_nueva("0.3.0", "0.3.0") is False
    assert act.hay_mas_nueva("0.4.0", "0.3.9") is False


# --- firma del manifiesto --------------------------------------------------


@sin_clave
def test_un_manifiesto_firmado_por_minat_se_abre():
    crudo = _firmar_manifiesto({"version": "0.4.0", "notas": "hola"})
    datos = act._verificar_manifiesto(crudo)
    assert datos["version"] == "0.4.0"


def test_un_manifiesto_sin_firma_valida_se_rechaza():
    sobre = {
        "payload": base64.urlsafe_b64encode(b'{"version":"9.9.9"}').decode().rstrip("="),
        "firma": base64.urlsafe_b64encode(b"x" * 64).decode().rstrip("="),
    }
    with pytest.raises(act.ErrorDeActualizacion):
        act._verificar_manifiesto(json.dumps(sobre).encode("utf-8"))


@sin_clave
def test_un_manifiesto_manipulado_despues_de_firmar_se_rechaza():
    crudo = _firmar_manifiesto({"version": "0.4.0"})
    sobre = json.loads(crudo)
    # Cambiar el payload deja la firma sin corresponder: debe fallar.
    sobre["payload"] = base64.urlsafe_b64encode(b'{"version":"9.9.9"}').decode().rstrip("=")
    with pytest.raises(act.ErrorDeActualizacion):
        act._verificar_manifiesto(json.dumps(sobre).encode("utf-8"))


# --- aplicar la interfaz ---------------------------------------------------


def test_aplicar_interfaz_reemplaza_los_archivos(tmp_path, monkeypatch):
    """Baja (simulada) una interfaz nueva y reemplaza la carpeta del local."""
    destino = tmp_path / "interfaz"
    destino.mkdir()
    (destino / "caja.html").write_text("VIEJO", encoding="utf-8")

    # Un zip con la versión "nueva".
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("caja.html", "NUEVO")
        z.writestr("assets/app.js", "console.log(1)")
    zip_bytes = buffer.getvalue()

    monkeypatch.setattr(act, "_bajar_verificado", lambda url, sha: zip_bytes)
    actualizacion = act.Actualizacion(
        version="0.4.0",
        notas="",
        hay_interfaz=True,
        hay_motor=False,
        url_interfaz="http://x/interfaz.zip",
        sha_interfaz=None,
        url_motor=None,
        sha_motor=None,
    )

    act.aplicar_interfaz(actualizacion, destino)

    assert (destino / "caja.html").read_text(encoding="utf-8") == "NUEVO"
    assert (destino / "assets" / "app.js").exists()
    # No quedan carpetas temporales de trabajo tiradas al lado.
    assert not (tmp_path / "interfaz.nueva").exists()
    assert not (tmp_path / "interfaz.anterior").exists()
