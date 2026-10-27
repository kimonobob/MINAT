"""Lo emitido sigue intacto en el disco, y si no, se sabe.

Cada prueba toca el disco de verdad: altera un byte, borra un archivo o
cambia un XML por otro bien firmado, y comprueba que la revisión lo vea.
"""

from pathlib import Path

import pytest

from app.tributacion.integridad import revisar
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_panel import _certificar, _sunat_responde

ENVIAR = "/api/v1/tributacion/enviar"


@pytest.fixture(autouse=True)
def en_carpeta_propia(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def dos_aceptadas(cliente_api, negocio, sesion, tmp_path, monkeypatch):
    from app.negocios.comprobantes import ComprobanteEmitido

    _certificar(negocio, sesion, tmp_path)
    _sunat_responde(monkeypatch, construir_cdr("0", "La Boleta ha sido aceptada"))
    cliente_api.post(ENVIAR, json=solicitud_boleta())
    cliente_api.post(
        ENVIAR,
        json=solicitud_boleta(
            items=[
                {
                    "codigo": "P002",
                    "descripcion": "Wantán frito",
                    "unidad_medida": "NIU",
                    "cantidad": "2",
                    "precio_unitario": "12.00",
                    "afectacion_igv": "10",
                }
            ]
        ),
    )
    return sesion.query(ComprobanteEmitido).order_by(ComprobanteEmitido.id).all()


def _tipos(sesion):
    return [(h.tipo, h.comprobante) for h in revisar(sesion)]


def test_lo_recien_emitido_esta_intacto(sesion, dos_aceptadas):
    assert revisar(sesion) == []


def test_un_xml_tocado_despues_de_firmarse_se_detecta(sesion, dos_aceptadas):
    """Alguien cambia el importe a mano: la firma ya no cierra."""
    archivo = Path(dos_aceptadas[0].xml_archivo)
    crudo = archivo.read_bytes()
    assert b"118.00" in crudo
    archivo.write_bytes(crudo.replace(b"118.00", b"18.00", 1))

    assert _tipos(sesion) == [("xml_alterado", dos_aceptadas[0].numeracion)]


def test_un_xml_cambiado_por_otro_bien_firmado_se_detecta(sesion, dos_aceptadas):
    """La firma es válida, pero es la de otro comprobante."""
    primero, segundo = dos_aceptadas
    Path(primero.xml_archivo).write_bytes(Path(segundo.xml_archivo).read_bytes())

    assert _tipos(sesion) == [("xml_reemplazado", primero.numeracion)]


def test_un_xml_que_falta_se_detecta(sesion, dos_aceptadas):
    Path(dos_aceptadas[1].xml_archivo).unlink()

    assert _tipos(sesion) == [("xml_faltante", dos_aceptadas[1].numeracion)]


def test_un_aceptado_sin_su_constancia_se_detecta(sesion, dos_aceptadas):
    Path(dos_aceptadas[0].cdr_archivo).unlink()

    hallazgos = revisar(sesion)
    assert [(h.tipo, h.severidad) for h in hallazgos] == [("cdr_faltante", "alta")]


def test_un_pendiente_no_tiene_por_que_tener_constancia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    from app.tributacion.sunat.cliente_soap import ClienteSunat, ErrorDeEnvio

    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)
    cliente_api.post(ENVIAR, json=solicitud_boleta())

    assert revisar(sesion) == []


def test_las_pruebas_escriben_en_su_carpeta_temporal(sesion, dos_aceptadas, tmp_path):
    """La red que faltaba: nada de esto puede caer en storage/ del proyecto."""
    for fila in dos_aceptadas:
        for archivo in (fila.xml_archivo, fila.cdr_archivo):
            assert Path(archivo).resolve().is_relative_to(tmp_path.resolve())
