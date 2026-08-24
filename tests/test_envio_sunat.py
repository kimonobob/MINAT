"""Empaquetado ZIP y cliente SOAP del billService.

La red no se toca: las respuestas de SUNAT se simulan. La prueba contra el
servicio real vive en `tests/test_beta_real.py` y está marcada para no
ejecutarse por defecto.
"""

import io
import zipfile
from decimal import Decimal

import httpx
import pytest

from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat.cliente_soap import (
    NS_SERVICIO,
    NS_SOAP,
    NS_WSSE,
    URL_BETA,
    ClienteSunat,
    Credenciales,
    ErrorDeEnvio,
    RechazoSunat,
)
from app.tributacion.sunat.empaquetado import (
    CODIFICACION_SUNAT,
    ErrorDeEmpaquetado,
    codificar,
    empaquetar,
    extraer_xml,
    nombre_zip,
)
from app.tributacion.sunat.xml_builder import generar_xml, nombre_archivo
from tests.conftest import construir_item

# --- nombres de archivo ----------------------------------------------------


def test_el_zip_se_llama_igual_que_el_xml():
    assert nombre_zip("20123456789-03-B001-00000001.xml") == ("20123456789-03-B001-00000001.zip")


@pytest.mark.parametrize("nombre", ["comprobante.txt", "sin-extension", ""])
def test_nombre_que_no_es_xml_falla(nombre):
    with pytest.raises(ErrorDeEmpaquetado):
        nombre_zip(nombre)


def test_el_nombre_sale_del_comprobante(comprobante_factory, cliente_dni):
    calculado = TaxCalculator().calcular(
        comprobante_factory(TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()])
    )
    assert nombre_archivo(calculado) == "20123456789-03-B001-00000001.xml"


# --- contenido del ZIP -----------------------------------------------------


def test_el_zip_lleva_solo_el_xml():
    """La carpeta 'dummy' del manual hace que SUNAT responda 0160."""
    paquete = empaquetar("doc.xml", "<Invoice/>")
    with zipfile.ZipFile(io.BytesIO(paquete)) as archivo:
        assert archivo.namelist() == ["doc.xml"]


def test_el_xml_va_en_iso_8859_1():
    """Sección 1.4.c del manual del programador."""
    paquete = empaquetar("doc.xml", '<?xml version="1.0" encoding="UTF-8"?><a>Ñandú</a>')
    with zipfile.ZipFile(io.BytesIO(paquete)) as archivo:
        crudo = archivo.read("doc.xml")
    assert "Ñandú".encode(CODIFICACION_SUNAT) in crudo
    assert b'encoding="ISO-8859-1"' in crudo


def test_la_declaracion_coincide_con_los_bytes():
    """Declarar UTF-8 y escribir Latin-1 hace que las tildes se lean como basura."""
    resultado = codificar('<?xml version="1.0" encoding="UTF-8" standalone="no"?><a/>')
    assert resultado.startswith(b'<?xml version="1.0" encoding="ISO-8859-1"')


def test_caracter_fuera_de_latin1_avisa_claro():
    with pytest.raises(ErrorDeEmpaquetado, match="ISO-8859-1"):
        codificar("<a>汉字</a>")


def test_extraer_el_xml_de_un_zip():
    paquete = empaquetar("R-doc.xml", "<ApplicationResponse/>")
    nombre, contenido = extraer_xml(paquete)
    assert nombre == "R-doc.xml"
    assert b"ApplicationResponse" in contenido


def test_una_respuesta_que_no_es_zip_avisa_claro():
    with pytest.raises(ErrorDeEmpaquetado, match="no es un ZIP"):
        extraer_xml(b"esto no es un zip")


# --- credenciales ----------------------------------------------------------


def test_el_usuario_concatena_ruc_y_usuario_sol():
    """WS-Security solo admite dos campos y la clave SOL tiene tres."""
    assert Credenciales.beta("20123456789").username == "20123456789MODDATOS"


def test_credenciales_propias():
    credenciales = Credenciales(ruc="20123456789", usuario="CAJERO01", password="x")
    assert credenciales.username == "20123456789CAJERO01"


# --- sobre SOAP ------------------------------------------------------------


def _capturar(monkeypatch) -> dict:
    capturado: dict = {}

    def falso_post(url, content, headers, timeout):
        capturado["url"] = url
        capturado["sobre"] = content.decode("utf-8")
        capturado["headers"] = headers
        return httpx.Response(
            200,
            content=(
                f'<soap:Envelope xmlns:soap="{NS_SOAP}">'
                "<soap:Body><ns2:sendBillResponse "
                f'xmlns:ns2="{NS_SERVICIO}">'
                "<applicationResponse>UEsDBA==</applicationResponse>"
                "</ns2:sendBillResponse></soap:Body></soap:Envelope>"
            ).encode(),
        )

    monkeypatch.setattr(httpx, "post", falso_post)
    return capturado


def test_el_sobre_lleva_las_credenciales_en_wsse(monkeypatch):
    capturado = _capturar(monkeypatch)
    ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"PK\x03\x04")
    sobre = capturado["sobre"]
    assert NS_WSSE in sobre
    assert "<wsse:Username>20123456789MODDATOS</wsse:Username>" in sobre
    assert "<wsse:Password>MODDATOS</wsse:Password>" in sobre


def test_el_sobre_manda_nombre_y_contenido_en_base64(monkeypatch):
    capturado = _capturar(monkeypatch)
    ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"PK\x03\x04")
    assert "<fileName>d.zip</fileName>" in capturado["sobre"]
    assert "<contentFile>UEsDBA==</contentFile>" in capturado["sobre"]
    assert capturado["url"] == URL_BETA
    assert capturado["headers"]["SOAPAction"] == "urn:sendBill"


def test_el_cdr_vuelve_con_prefijo_r(monkeypatch):
    _capturar(monkeypatch)
    respuesta = ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante(
        "20123456789-03-B001-00000001.zip", b"PK\x03\x04"
    )
    assert respuesta.nombre_zip == "R-20123456789-03-B001-00000001.zip"
    assert respuesta.contenido_zip == b"PK\x03\x04"


# --- errores ---------------------------------------------------------------


def test_un_soap_fault_se_convierte_en_rechazo(monkeypatch):
    def falso_post(url, content, headers, timeout):
        return httpx.Response(
            500,
            content=(
                f'<soap:Envelope xmlns:soap="{NS_SOAP}"><soap:Body><soap:Fault>'
                "<faultcode>soap-env:Client.3205</faultcode>"
                "<faultstring>Debe consignar el tipo de operacion</faultstring>"
                "</soap:Fault></soap:Body></soap:Envelope>"
            ).encode(),
        )

    monkeypatch.setattr(httpx, "post", falso_post)
    with pytest.raises(RechazoSunat) as error:
        ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"x")
    assert error.value.codigo == "3205"
    assert "tipo de operacion" in error.value.mensaje
    assert "3205" in str(error.value)


def test_una_caida_de_red_no_se_confunde_con_un_rechazo(monkeypatch):
    def falso_post(url, content, headers, timeout):
        raise httpx.ConnectTimeout("timeout")

    monkeypatch.setattr(httpx, "post", falso_post)
    with pytest.raises(ErrorDeEnvio, match="No se pudo contactar"):
        ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"x")


def test_una_respuesta_sin_applicationresponse_avisa(monkeypatch):
    def falso_post(url, content, headers, timeout):
        return httpx.Response(200, content=f'<soap:Envelope xmlns:soap="{NS_SOAP}"/>'.encode())

    monkeypatch.setattr(httpx, "post", falso_post)
    with pytest.raises(ErrorDeEnvio, match="applicationResponse"):
        ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"x")


def test_una_pagina_de_error_no_se_confunde_con_una_respuesta(monkeypatch):
    """Un 502 del balanceador es HTML bien formado: sin mirar el status HTTP
    se leería como una respuesta legítima a la que le falta un tag."""

    def falso_post(url, content, headers, timeout):
        return httpx.Response(502, content=b"<html>Bad Gateway</html>")

    monkeypatch.setattr(httpx, "post", falso_post)
    with pytest.raises(ErrorDeEnvio, match="HTTP 502"):
        ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"x")


def test_una_respuesta_ilegible_avisa(monkeypatch):
    def falso_post(url, content, headers, timeout):
        return httpx.Response(200, content=b"no <<< es xml")

    monkeypatch.setattr(httpx, "post", falso_post)
    with pytest.raises(ErrorDeEnvio, match="no es XML"):
        ClienteSunat(Credenciales.beta("20123456789")).enviar_comprobante("d.zip", b"x")


# --- la cadena completa, sin red -------------------------------------------


def test_del_comprobante_al_zip(comprobante_factory, cliente_dni):
    calculado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="30.00", cantidad="2")],
        )
    )
    nombre = nombre_archivo(calculado)
    paquete = empaquetar(nombre, generar_xml(calculado))
    with zipfile.ZipFile(io.BytesIO(paquete)) as archivo:
        assert archivo.namelist() == [nombre]
        contenido = archivo.read(nombre).decode(CODIFICACION_SUNAT)
    assert "<cbc:ID>B001-00000001</cbc:ID>" in contenido


def test_el_precio_declarado_es_el_efectivo_tras_descuento(comprobante_factory, cliente_dni):
    """ERROR 3270: SUNAT recalcula (valor de venta + tributos) / cantidad."""
    calculado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="30.00", cantidad="2", descuento="5.00")],
        )
    )
    item = calculado.items[0]
    esperado = (item.valor_venta + item.igv) / Decimal("2")
    assert item.precio_venta_unitario == esperado.quantize(Decimal("0.0000000001"))
    assert item.precio_venta_unitario < item.precio_unitario
