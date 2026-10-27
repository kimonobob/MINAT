"""Un certificado cargado que no abre se avisa antes de la primera venta.

Antes no había alerta: el panel callaba y el negocio se enteraba cuando la
caja no podía firmar. Así pasaron sin aviso dos certificados reales que las
pruebas pisaron en storage/certificates.
"""

from __future__ import annotations

import pytest

from app.core.config import settings
from app.negocios.consultas import alertas_de, vigencia_certificado
from scripts.certificado_pruebas import crear_certificado_autofirmado


@pytest.fixture
def con_certificado(tmp_path, sesion, negocio):
    ruta = tmp_path / f"{negocio.ruc}.pfx"
    ruta.write_bytes(crear_certificado_autofirmado(ruc=negocio.ruc, password="la-buena"))
    negocio.certificado_ruta = str(ruta)
    negocio.certificado_password = "la-buena"
    sesion.commit()
    return ruta


def _ilegibles(sesion, negocio) -> list:
    return [a for a in alertas_de(sesion, negocio) if a.tipo == "certificado_ilegible"]


def test_un_certificado_que_abre_no_avisa_nada(sesion, negocio, con_certificado):
    assert _ilegibles(sesion, negocio) == []


def test_si_otro_archivo_pisa_el_certificado_se_avisa(sesion, negocio, con_certificado):
    """Lo que pasó: el archivo cambió y la contraseña guardada ya no lo abre."""
    con_certificado.write_bytes(crear_certificado_autofirmado(ruc=negocio.ruc, password="demo"))

    (alerta,) = _ilegibles(sesion, negocio)

    assert alerta.severidad.value == "critica"
    assert "no abre con la contraseña guardada" in alerta.detalle
    assert "demo" not in alerta.detalle


def test_si_falta_el_archivo_se_avisa(sesion, negocio, con_certificado):
    con_certificado.unlink()

    (alerta,) = _ilegibles(sesion, negocio)
    assert "no está el archivo" in alerta.detalle


def test_con_otra_llave_maestra_avisa_y_el_panel_no_se_cae(
    sesion, negocio, con_certificado, monkeypatch
):
    from cryptography.fernet import Fernet

    monkeypatch.setattr(settings, "MINAT_LLAVE_MAESTRA", Fernet.generate_key().decode())

    (alerta,) = _ilegibles(sesion, negocio)
    assert "llave maestra" in alerta.detalle
    assert vigencia_certificado(negocio) is None


def test_al_volver_a_cargar_la_contrasena_la_alerta_se_va(sesion, negocio, con_certificado):
    con_certificado.write_bytes(crear_certificado_autofirmado(ruc=negocio.ruc, password="nueva"))
    assert _ilegibles(sesion, negocio)

    negocio.certificado_password = "nueva"
    sesion.commit()

    assert _ilegibles(sesion, negocio) == []
