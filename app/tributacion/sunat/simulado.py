"""Una SUNAT de mentira, para trabajar sin red (SUNAT_ENV=simulado).

Sirve para lo que no necesita a SUNAT de verdad: una demostración a un
cliente, capacitar a una cajera, probar la interfaz sin internet. Acepta
todo y devuelve constancias con la misma forma que las reales, así que el
resto de MINAT -registro, alertas, ticket, resumen- funciona igual.

Lo que NO es: una prueba de que algo funcionará con SUNAT. Para eso está
beta. Y lo que no debe pasar nunca: que un comprobante simulado se confunda
con uno real. Por eso cada constancia lo dice en su descripción, el ticket
de un resumen empieza con "SIM-", y la consulta de constancias responde que
no hay nada que consultar.

Va en su propia carpeta de datos: si se simula sobre la base de un local de
verdad, sus reportes y su contabilidad mezclarían ventas de mentira.
"""

from __future__ import annotations

import io
import zipfile
from xml.sax.saxutils import escape

from app.tributacion.domain.tiempo import ahora_peru_naive
from app.tributacion.sunat.cliente_soap import (
    Credenciales,
    EstadoTicket,
    RespuestaConsultaCdr,
    RespuestaSunat,
    RespuestaTicket,
)

URL_SIMULADA = "simulado://sunat"

DESCRIPCION = "SIMULADO por MINAT: no se envió a SUNAT y no tiene valor tributario"

# El ticket de un resumen lleva su identificador adentro: cada llamada crea
# un cliente nuevo, así que no hay dónde recordarlo entre el envío y la
# consulta.
PREFIJO_TICKET = "SIM-"


def _constancia(documento: str, ruc: str) -> bytes:
    """Un ApplicationResponse con la forma del de SUNAT, código 0."""
    ahora = ahora_peru_naive()
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<ar:ApplicationResponse
  xmlns:ar="urn:oasis:names:specification:ubl:schema:xsd:ApplicationResponse-2"
  xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
  xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2">
  <cbc:ID>SIMULADO</cbc:ID>
  <cbc:ResponseDate>{ahora.date().isoformat()}</cbc:ResponseDate>
  <cbc:ResponseTime>{ahora.time().strftime("%H:%M:%S")}</cbc:ResponseTime>
  <cac:ReceiverParty><cac:PartyIdentification><cbc:ID>{escape(ruc)}</cbc:ID>
    </cac:PartyIdentification></cac:ReceiverParty>
  <cac:DocumentResponse>
    <cac:Response>
      <cbc:ReferenceID>{escape(documento)}</cbc:ReferenceID>
      <cbc:ResponseCode>0</cbc:ResponseCode>
      <cbc:Description>{DESCRIPCION}</cbc:Description>
    </cac:Response>
    <cac:DocumentReference><cbc:ID>{escape(documento)}</cbc:ID></cac:DocumentReference>
  </cac:DocumentResponse>
</ar:ApplicationResponse>""".encode()


def _zip(nombre: str, contenido: bytes) -> bytes:
    bufer = io.BytesIO()
    with zipfile.ZipFile(bufer, "w", zipfile.ZIP_DEFLATED) as paquete:
        paquete.writestr(nombre, contenido)
    return bufer.getvalue()


def _documento(nombre_zip: str) -> str:
    """'20123456789-03-B001-00000001.zip' -> 'B001-00000001'.

    También sirve para un resumen: '...-RC-20261027-1.zip' -> 'RC-20261027-1'.
    """
    partes = nombre_zip.removesuffix(".zip").split("-")
    return "-".join(partes[2:] if partes[1].isdigit() else partes[1:])


class ClienteSunatSimulado:
    """La misma cara que `ClienteSunat`, sin red."""

    def __init__(self, credenciales: Credenciales, url: str = URL_SIMULADA, **_) -> None:
        self.credenciales = credenciales
        self.url = url

    def enviar_comprobante(self, nombre_zip: str, contenido_zip: bytes) -> RespuestaSunat:
        nombre_xml = nombre_zip.removesuffix(".zip") + ".xml"
        return RespuestaSunat(
            nombre_zip=f"R-{nombre_zip}",
            contenido_zip=_zip(
                f"R-{nombre_xml}", _constancia(_documento(nombre_zip), self.credenciales.ruc)
            ),
        )

    def enviar_resumen(self, nombre_zip: str, contenido_zip: bytes) -> str:
        return PREFIJO_TICKET + _documento(nombre_zip)

    def consultar_ticket(self, ticket: str) -> RespuestaTicket:
        resumen = ticket.removeprefix(PREFIJO_TICKET)
        return RespuestaTicket(
            estado=EstadoTicket.PROCESADO,
            contenido_zip=_zip(f"R-{resumen}.xml", _constancia(resumen, self.credenciales.ruc)),
        )

    def consultar_cdr(self, tipo: str, serie: str, numero: int) -> RespuestaConsultaCdr:
        return RespuestaConsultaCdr(
            codigo="SIM",
            mensaje="Simulado: no hay constancias que consultar",
            contenido_zip=None,
        )


__all__ = ["DESCRIPCION", "URL_SIMULADA", "ClienteSunatSimulado"]
