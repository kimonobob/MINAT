"""Una constancia solo vale para el documento del que habla.

Antes, el primer envío anotaba la constancia que llegara sin mirarla, y el
reintento comparaba serie y número pero aceptaba una que no dijera de qué
era. Con eso, una respuesta cruzada daba por aceptado un comprobante que
SUNAT no aceptó. No es teórico: en la carpeta real del desarrollo hay una
constancia de B001-2 que dice ser de B001-1, la dejaron unas pruebas.

Lo que se fija acá: RUC, serie y número siempre; el tipo cuando el nombre
del XML lo trae; y que una constancia que no corresponde deje el
comprobante pendiente en vez de anotarla.
"""

import io
import zipfile

import pytest
from sqlalchemy import select

from app.negocios.comprobantes import ComprobanteEmitido
from app.tributacion import reintento
from app.tributacion.sunat.cdr import (
    EstadoComprobante,
    discrepancia_de_comprobante,
    discrepancia_de_resumen,
    leer_cdr,
)
from app.tributacion.sunat.cliente_soap import ClienteSunat, RespuestaSunat
from tests.conftest import solicitud_boleta
from tests.test_cdr import construir_cdr
from tests.test_panel import _certificar

RUC = "20123456789"
DE_B001_1 = construir_cdr("0", "La Boleta numero B001-00000001, ha sido aceptada")
BASE = "/api/v1"


def _discrepancia(cdr: bytes = DE_B001_1, nombre: str | None = None, **esperado):
    pedido = {"ruc": RUC, "tipo": "03", "serie": "B001", "numero": 1} | esperado
    return discrepancia_de_comprobante(leer_cdr(cdr), nombre, **pedido)


# --- la regla --------------------------------------------------------------


def test_la_constancia_del_mismo_comprobante_corresponde():
    assert _discrepancia(nombre=f"R-{RUC}-03-B001-00000001.xml") is None


def test_el_numero_se_compara_como_numero():
    assert _discrepancia(DE_B001_1.replace(b"B001-00000001", b"B001-1")) is None


def test_otro_numero_no_corresponde():
    assert _discrepancia(numero=2) == "es de B001-00000001"


def test_otra_serie_no_corresponde():
    assert _discrepancia(serie="B002") == "es de B001-00000001"


def test_otro_ruc_no_corresponde():
    assert (
        _discrepancia(DE_B001_1.replace(RUC.encode(), b"20987654321")) == "es del RUC 20987654321"
    )


def test_sin_ruc_no_se_da_por_buena():
    sin_ruc = DE_B001_1.replace(f"<cbc:ID>{RUC}</cbc:ID>".encode(), b"<cbc:ID></cbc:ID>")
    assert _discrepancia(sin_ruc) == "no dice de qué RUC es"


def test_sin_referencia_no_se_da_por_buena():
    """Antes se aceptaba "porque llegó como respuesta a este archivo"."""
    sin_referencia = DE_B001_1.replace(
        b"<cbc:ReferenceID>B001-00000001</cbc:ReferenceID>", b"<cbc:ReferenceID/>"
    )
    assert _discrepancia(sin_referencia) == "no dice de qué comprobante es"


def test_el_ruc_puede_venir_con_el_tipo_de_documento_delante():
    con_tipo = DE_B001_1.replace(
        f"<cbc:ID>{RUC}</cbc:ID>".encode(), f"<cbc:ID>6-{RUC}</cbc:ID>".encode()
    )
    assert _discrepancia(con_tipo) is None


def test_una_nota_con_la_misma_serie_y_numero_se_distingue_por_el_archivo():
    """La boleta B001-1 y su nota de crédito B001-1 pueden existir a la vez."""
    motivo = _discrepancia(nombre=f"R-{RUC}-07-B001-00000001.xml", tipo="03")
    assert motivo == f"su archivo es R-{RUC}-07-B001-00000001.xml"


def test_un_nombre_sin_el_patron_no_decide():
    assert _discrepancia(nombre="R-doc.xml") is None
    assert _discrepancia(nombre="dummy/R-doc.xml") is None


def test_un_resumen_se_identifica_por_su_identificador():
    cdr = leer_cdr(DE_B001_1.replace(b"B001-00000001", b"RC-20260824-1"))
    assert discrepancia_de_resumen(cdr, ruc=RUC, identificador="RC-20260824-1") is None
    assert discrepancia_de_resumen(cdr, ruc=RUC, identificador="RC-20260824-2") == (
        "es de RC-20260824-1"
    )
    assert discrepancia_de_resumen(cdr, ruc="20987654321", identificador="RC-20260824-1") == (
        f"es del RUC {RUC}"
    )


# --- en el envío y en el reintento ----------------------------------------


@pytest.fixture(autouse=True)
def en_carpeta_propia(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)


@pytest.fixture(autouse=True)
def sin_margen_en_vuelo(monkeypatch):
    from datetime import timedelta

    monkeypatch.setattr(reintento, "margen_en_vuelo", lambda: timedelta(0))


def _sunat_contesta_con(monkeypatch, cdr: bytes, nombre_xml: str = "R-doc.xml") -> None:
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w") as paquete:
        paquete.writestr(nombre_xml, cdr)
    monkeypatch.setattr(
        ClienteSunat,
        "enviar_comprobante",
        lambda self, nombre, datos: RespuestaSunat(
            nombre_zip=f"R-{nombre}", contenido_zip=bufer.getvalue()
        ),
    )


def _filas(sesion):
    sesion.expire_all()
    return sesion.scalars(select(ComprobanteEmitido).order_by(ComprobanteEmitido.id)).all()


def test_el_primer_envio_no_anota_la_constancia_de_otro(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta())  # B001-1
    _sunat_contesta_con(monkeypatch, DE_B001_1)

    r = cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta())  # B001-2

    assert r.status_code == 502
    assert "no es de B001-00000002" in r.json()["detail"]
    segunda = _filas(sesion)[1]
    assert segunda.estado == EstadoComprobante.PENDIENTE.value
    assert segunda.cdr_archivo is None
    assert "no corresponde" in segunda.descripcion_sunat


def test_el_primer_envio_no_anota_una_constancia_de_otro_tipo(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_contesta_con(monkeypatch, DE_B001_1, nombre_xml=f"R-{negocio.ruc}-07-B001-00000001.xml")

    r = cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta())

    assert r.status_code == 502
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.PENDIENTE.value


def test_la_constancia_correcta_se_anota_igual_que_siempre(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    _certificar(negocio, sesion, tmp_path)
    _sunat_contesta_con(monkeypatch, DE_B001_1, nombre_xml=f"R-{negocio.ruc}-03-B001-00000001.xml")

    r = cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta())

    assert r.status_code == 200, r.text
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.ACEPTADO.value


def test_el_reintento_no_anota_una_constancia_sin_referencia(
    cliente_api, negocio, sesion, tmp_path, monkeypatch
):
    from app.tributacion.sunat.cliente_soap import ErrorDeEnvio

    _certificar(negocio, sesion, tmp_path)

    def caida(self, nombre, datos):
        raise ErrorDeEnvio("SUNAT no responde")

    monkeypatch.setattr(ClienteSunat, "enviar_comprobante", caida)
    assert (
        cliente_api.post(f"{BASE}/tributacion/enviar", json=solicitud_boleta()).status_code == 502
    )

    _sunat_contesta_con(
        monkeypatch,
        DE_B001_1.replace(
            b"<cbc:ReferenceID>B001-00000001</cbc:ReferenceID>", b"<cbc:ReferenceID/>"
        ),
    )
    r = cliente_api.post(f"{BASE}/tributacion/pendientes/reintentar")

    cuerpo = r.json()
    assert cuerpo["resueltos"] == 0
    assert "no dice de qué comprobante es" in cuerpo["resultados"][0]["detalle"]
    (fila,) = _filas(sesion)
    assert fila.estado == EstadoComprobante.PENDIENTE.value
    assert fila.cdr_archivo is None
