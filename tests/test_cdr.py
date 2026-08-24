"""Lectura de la Constancia de Recepción.

Los CDR de estas pruebas reproducen la estructura real que devuelve
e-beta.sunat.gob.pe, y los textos de observación son literales capturados de
respuestas reales del servicio.
"""

import pytest

from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.sunat.cdr import (
    ConstanciaRecepcion,
    ErrorDeCDR,
    EstadoComprobante,
    Observacion,
    TipoRespuesta,
    clasificar,
    leer_cdr,
)

pytest.importorskip("lxml.etree")

# Observaciones textuales devueltas por SUNAT beta.
OBSERVACION_LISTNAME = (
    "4252 - El dato ingresado como atributo @listName es incorrecto. - "
    'INFO: 4252 (nodo: "cbc:InvoiceTypeCode/listName" valor: '
    '"SUNAT:Identificador de Tipo de Documento")'
)
OBSERVACION_SCHEMENAME = (
    "4255 - El dato ingresado como atributo @schemeName es incorrecto. - "
    'INFO: 4255 (nodo: "cbc:ID/schemeName" valor: "Documento de Identidad")'
)


def construir_cdr(codigo: str, descripcion: str, notas: tuple[str, ...] = ()) -> bytes:
    """Arma un ApplicationResponse con la forma real del CDR de SUNAT."""
    bloque_notas = "".join(f"<cbc:Note>{nota}</cbc:Note>" for nota in notas)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ar:ApplicationResponse
  xmlns:ar="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>1787540710500</cbc:ID>
  <cbc:ResponseDate>2026-08-23</cbc:ResponseDate>
  <cbc:ResponseTime>23:05:10</cbc:ResponseTime>
  <cac:SenderParty><cac:PartyIdentification><cbc:ID>20131312955</cbc:ID>
    </cac:PartyIdentification></cac:SenderParty>
  <cac:ReceiverParty><cac:PartyIdentification><cbc:ID>20123456789</cbc:ID>
    </cac:PartyIdentification></cac:ReceiverParty>
  <cac:DocumentResponse>
    <cac:Response>
      <cbc:ReferenceID>B001-00000001</cbc:ReferenceID>
      <cbc:ResponseCode>{codigo}</cbc:ResponseCode>
      <cbc:Description>{descripcion}</cbc:Description>
      {bloque_notas}
    </cac:Response>
    <cac:DocumentReference><cbc:ID>B001-00000001</cbc:ID></cac:DocumentReference>
  </cac:DocumentResponse>
</ar:ApplicationResponse>""".encode()


# --- clasificación por rangos (manual del programador, 4.1) ----------------


@pytest.mark.parametrize(
    ("codigo", "esperado"),
    [
        ("0", TipoRespuesta.ACEPTADO),
        ("100", TipoRespuesta.EXCEPCION_SUNAT),
        ("160", TipoRespuesta.EXCEPCION_SUNAT),
        ("999", TipoRespuesta.EXCEPCION_SUNAT),
        ("1000", TipoRespuesta.EXCEPCION_CONTRIBUYENTE),
        ("1008", TipoRespuesta.EXCEPCION_CONTRIBUYENTE),
        ("1999", TipoRespuesta.EXCEPCION_CONTRIBUYENTE),
        ("2000", TipoRespuesta.RECHAZO),
        ("3205", TipoRespuesta.RECHAZO),
        ("3999", TipoRespuesta.RECHAZO),
        ("4000", TipoRespuesta.OBSERVACION),
        ("4252", TipoRespuesta.OBSERVACION),
    ],
)
def test_los_rangos_oficiales(codigo, esperado):
    assert clasificar(codigo) is esperado


def test_clasificar_acepta_enteros():
    assert clasificar(0) is TipoRespuesta.ACEPTADO
    assert clasificar(3270) is TipoRespuesta.RECHAZO


def test_codigo_no_numerico_falla():
    with pytest.raises(ErrorDeCDR, match="no numérico"):
        clasificar("ABC")


def test_codigo_fuera_de_rango_falla():
    with pytest.raises(ErrorDeCDR, match="fuera de los rangos"):
        clasificar("50")


# --- lectura del CDR -------------------------------------------------------


def test_cdr_aceptado():
    constancia = leer_cdr(construir_cdr("0", "La Boleta numero B001-00000001, ha sido aceptada"))
    assert constancia.codigo == "0"
    assert constancia.estado is EstadoComprobante.ACEPTADO
    assert constancia.aceptado is True
    assert constancia.comprobante == "B001-00000001"
    assert constancia.ruc_emisor == "20123456789"
    assert constancia.fecha_respuesta == "2026-08-23"
    assert constancia.hora_respuesta == "23:05:10"
    assert constancia.observaciones == []


def test_cdr_aceptado_con_observaciones():
    """Las observaciones NO invalidan: el comprobante queda registrado."""
    constancia = leer_cdr(
        construir_cdr(
            "0",
            "La Boleta numero B001-00000001, ha sido aceptada",
            (OBSERVACION_LISTNAME, OBSERVACION_SCHEMENAME),
        )
    )
    assert constancia.aceptado is True
    assert constancia.estado is EstadoComprobante.ACEPTADO_CON_OBSERVACIONES
    assert [o.codigo for o in constancia.observaciones] == ["4252", "4255"]
    assert "listName" in constancia.observaciones[0].descripcion


def test_cdr_rechazado():
    constancia = leer_cdr(
        construir_cdr("2335", "El comprobante no cumple con el formato establecido")
    )
    assert constancia.aceptado is False
    assert constancia.estado is EstadoComprobante.RECHAZADO
    assert constancia.tipo is TipoRespuesta.RECHAZO


def test_el_resumen_cabe_en_una_linea():
    constancia = leer_cdr(construir_cdr("0", "La Boleta ha sido aceptada"))
    assert constancia.resumen() == "[0] La Boleta ha sido aceptada"

    con_notas = leer_cdr(construir_cdr("0", "La Boleta ha sido aceptada", (OBSERVACION_LISTNAME,)))
    assert "1 observaciones" in con_notas.resumen()


# --- la numeración de la factura se quema con el rechazo -------------------


def test_una_factura_rechazada_quema_su_numero():
    """Manual 4.1: en facturas el número se considera utilizado.

    Reintentar con el mismo correlativo produce un segundo rechazo; hay que
    emitir un documento nuevo.
    """
    rechazado = leer_cdr(construir_cdr("2335", "rechazada"))
    assert rechazado.consume_numeracion(TipoComprobante.FACTURA) is True


def test_una_factura_aceptada_no_quema_nada():
    aceptado = leer_cdr(construir_cdr("0", "aceptada"))
    assert aceptado.consume_numeracion(TipoComprobante.FACTURA) is False


def test_una_boleta_rechazada_no_sigue_la_regla_de_la_factura():
    rechazado = leer_cdr(construir_cdr("2335", "rechazada"))
    assert rechazado.consume_numeracion(TipoComprobante.BOLETA) is False


# --- observaciones sueltas -------------------------------------------------


def test_una_nota_sin_codigo_se_conserva_entera():
    observacion = Observacion.desde_nota("aviso sin codigo delante")
    assert observacion.codigo == ""
    assert observacion.descripcion == "aviso sin codigo delante"


def test_una_nota_con_codigo_se_parte_en_dos():
    observacion = Observacion.desde_nota(OBSERVACION_LISTNAME)
    assert observacion.codigo == "4252"
    assert observacion.descripcion.startswith("El dato ingresado")


# --- entradas rotas --------------------------------------------------------


def test_un_xml_que_no_es_cdr_falla():
    with pytest.raises(ErrorDeCDR, match="ApplicationResponse"):
        leer_cdr(b"<Invoice/>")


def test_un_xml_invalido_falla():
    with pytest.raises(ErrorDeCDR, match="no es XML"):
        leer_cdr(b"<<< roto")


def test_un_cdr_sin_response_falla():
    crudo = (
        b'<ar:ApplicationResponse xmlns:ar="urn:oasis:names:specification:'
        b'ubl:schema:xsd:ApplicationResponse-2"/>'
    )
    with pytest.raises(ErrorDeCDR, match="DocumentResponse"):
        leer_cdr(crudo)


def test_un_cdr_sin_codigo_falla():
    crudo = construir_cdr("", "sin codigo")
    with pytest.raises(ErrorDeCDR, match="ResponseCode"):
        leer_cdr(crudo)


# --- el CDR real guardado --------------------------------------------------


def test_el_cdr_real_de_sunat_se_lee(tmp_path):
    """Si hay CDR guardados de envíos reales, deben poder leerse."""
    import glob
    from pathlib import Path

    from app.tributacion.sunat.empaquetado import extraer_xml

    guardados = sorted(glob.glob("storage/cdr/*.zip"))
    if not guardados:
        pytest.skip("No hay CDR guardados; se generan con: pytest -m beta")

    _, xml = extraer_xml(Path(guardados[-1]).read_bytes())
    constancia = leer_cdr(xml)
    assert isinstance(constancia, ConstanciaRecepcion)
    assert constancia.ruc_emisor
    assert constancia.comprobante
    assert constancia.tipo is TipoRespuesta.ACEPTADO
