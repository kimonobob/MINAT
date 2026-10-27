"""Un XML que llega de afuera no puede hacer que MINAT lea su disco.

Se ataca de verdad: un archivo con un "secreto" en una carpeta temporal y
un XML que intenta meterlo en el documento con una entidad externa (XXE).
Si alguna lectura lo resolviera, el secreto aparecería en lo leído.
"""

import httpx
import pytest

from app.tributacion.sunat import xml_seguro
from app.tributacion.sunat.cdr import ErrorDeCDR, leer_cdr
from app.tributacion.sunat.cliente_soap import ClienteSunat, Credenciales, RechazoSunat
from app.tributacion.sunat.representacion import ErrorDeRepresentacion, resumen_de_firma
from tests.test_cdr import construir_cdr

SECRETO = "SECRETO-QUE-NO-DEBE-SALIR"


@pytest.fixture
def entidad_al_disco(tmp_path) -> str:
    blanco = tmp_path / "blanco.txt"
    blanco.write_text(SECRETO, encoding="utf-8")
    return f'<!DOCTYPE x [<!ENTITY robo SYSTEM "{blanco.as_uri()}">]>'


def test_una_entidad_externa_no_se_resuelve(entidad_al_disco):
    documento = xml_seguro.leer(f"{entidad_al_disco}<a>&robo;</a>".encode())

    from lxml import etree

    assert SECRETO not in etree.tostring(documento, encoding="unicode")
    assert SECRETO not in "".join(documento.itertext())


def test_la_bomba_de_entidades_no_explota():
    """Seis niveles de diez: un millón de caracteres si se expandiera."""
    niveles = '<!ENTITY a "aaaaaaaaaa">' + "".join(
        f'<!ENTITY {n} "{("&" + p + ";") * 10}">' for p, n in zip("abcde", "bcdef", strict=True)
    )
    from lxml import etree

    try:
        documento = xml_seguro.leer(f"<!DOCTYPE l [{niveles}]><l>&f;</l>".encode())
    except etree.XMLSyntaxError:
        return  # libxml2 lo corta por amplificación: también es seguro
    assert len("".join(documento.itertext())) < 1000


def test_un_cdr_con_una_entidad_externa_no_trae_el_archivo(entidad_al_disco):
    cdr = construir_cdr("0", "&robo;")
    cdr = cdr.replace(
        b"<ar:ApplicationResponse", entidad_al_disco.encode() + b"<ar:ApplicationResponse", 1
    )
    cdr = cdr.replace(b'<?xml version="1.0" encoding="UTF-8"?>', b"", 1)

    try:
        constancia = leer_cdr(cdr)
    except ErrorDeCDR:
        return  # rechazarlo también es correcto
    assert SECRETO not in constancia.descripcion


def test_una_respuesta_soap_con_una_entidad_externa_no_trae_el_archivo(
    entidad_al_disco, monkeypatch
):
    sobre = (
        f"{entidad_al_disco}"
        '<soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/">'
        "<soap-env:Body><soap-env:Fault><faultcode>soap-env:Client.0100</faultcode>"
        "<faultstring>&robo;</faultstring></soap-env:Fault></soap-env:Body></soap-env:Envelope>"
    )
    monkeypatch.setattr(httpx, "post", lambda *a, **k: httpx.Response(500, content=sobre.encode()))
    cliente = ClienteSunat(Credenciales(ruc="20123456789", usuario="U", password="x"))

    with pytest.raises(RechazoSunat) as rechazo:
        cliente.enviar_comprobante("x.zip", b"zip")

    assert SECRETO not in rechazo.value.mensaje


def test_la_representacion_no_lee_entidades(entidad_al_disco):
    xml = (
        f"{entidad_al_disco}"
        '<Invoice xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'
        "<ds:DigestValue>&robo;</ds:DigestValue></Invoice>"
    )
    try:
        resumen = resumen_de_firma(xml)
    except ErrorDeRepresentacion:
        return
    assert SECRETO not in resumen
