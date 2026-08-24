"""Cliente SOAP del billService de SUNAT.

Se arma el sobre SOAP a mano en lugar de usar una librería WSDL: el servicio
tiene una sola operación relevante (`sendBill`) y una cabecera WS-Security
mínima, así que una dependencia extra solo agregaría capas donde depurar.

Estructura del sobre, transcrita del "Manual del programador" (sección 2.5):

    <soapenv:Envelope xmlns:soapenv=... xmlns:ser="http://service.sunat.gob.pe"
                      xmlns:wsse=...>
      <soapenv:Header>
        <wsse:Security><wsse:UsernameToken>
          <wsse:Username>20100066603MODDATOS</wsse:Username>
          <wsse:Password>moddatos</wsse:Password>
        </wsse:UsernameToken></wsse:Security>
      </soapenv:Header>
      <soapenv:Body>
        <ser:sendBill>
          <fileName>...zip</fileName>
          <contentFile>...base64...</contentFile>
        </ser:sendBill>
      </soapenv:Body>
    </soapenv:Envelope>

En beta, según la sección 2.3 del manual, el usuario es `[RUC]MODDATOS` con
contraseña `MODDATOS`, y **no** hace falta un certificado registrado en
SUNAT: por eso el certificado autofirmado de `scripts/certificado_pruebas`
alcanza para probar toda la cadena.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from xml.sax.saxutils import escape

import httpx
from lxml import etree

NS_SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS_SERVICIO = "http://service.sunat.gob.pe"
NS_WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"

URL_BETA = "https://e-beta.sunat.gob.pe/ol-ti-itcpfegem-beta/billService"
URL_PRODUCCION = "https://e-factura.sunat.gob.pe/ol-ti-itcpfegem/billService"

USUARIO_BETA = "MODDATOS"
PASSWORD_BETA = "MODDATOS"

TIEMPO_LIMITE = 60.0


class ErrorDeEnvio(Exception):
    """No se pudo completar el envío (red, credenciales, SOAP Fault)."""


@dataclass(frozen=True)
class RechazoSunat(Exception):
    """SUNAT respondió un SOAP Fault: el comprobante no fue aceptado.

    El código es el número del catálogo de códigos de retorno; por ejemplo
    2335 o 3033. Interpretarlos a fondo es trabajo del Hito 6.
    """

    codigo: str
    mensaje: str

    def __str__(self) -> str:
        return f"SUNAT rechazó el envío [{self.codigo}]: {self.mensaje}"


@dataclass(frozen=True)
class Credenciales:
    """Clave SOL del emisor.

    WS-Security UsernameToken solo admite dos campos, así que el RUC y el
    usuario SOL se concatenan en Username (sección 2.2 del manual).
    """

    ruc: str
    usuario: str
    password: str

    @classmethod
    def beta(cls, ruc: str) -> Credenciales:
        return cls(ruc=ruc, usuario=USUARIO_BETA, password=PASSWORD_BETA)

    @property
    def username(self) -> str:
        return f"{self.ruc}{self.usuario}"


@dataclass(frozen=True)
class RespuestaSunat:
    """Lo que devuelve `sendBill`: un ZIP con el CDR dentro."""

    nombre_zip: str
    contenido_zip: bytes


def _sobre_send_bill(credenciales: Credenciales, nombre: str, zip_base64: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="{NS_SOAP}" xmlns:ser="{NS_SERVICIO}" xmlns:wsse="{NS_WSSE}">
  <soapenv:Header>
    <wsse:Security>
      <wsse:UsernameToken>
        <wsse:Username>{escape(credenciales.username)}</wsse:Username>
        <wsse:Password>{escape(credenciales.password)}</wsse:Password>
      </wsse:UsernameToken>
    </wsse:Security>
  </soapenv:Header>
  <soapenv:Body>
    <ser:sendBill>
      <fileName>{escape(nombre)}</fileName>
      <contentFile>{zip_base64}</contentFile>
    </ser:sendBill>
  </soapenv:Body>
</soapenv:Envelope>""".encode()


class ClienteSunat:
    """Envía comprobantes al billService y devuelve el CDR sin interpretar."""

    def __init__(
        self,
        credenciales: Credenciales,
        url: str = URL_BETA,
        tiempo_limite: float = TIEMPO_LIMITE,
    ) -> None:
        self.credenciales = credenciales
        self.url = url
        self.tiempo_limite = tiempo_limite

    def enviar_comprobante(self, nombre_zip: str, contenido_zip: bytes) -> RespuestaSunat:
        """Invoca `sendBill`.

        Devuelve el ZIP con el CDR. Si SUNAT responde un SOAP Fault, se
        levanta `RechazoSunat` con el código de retorno: es una respuesta
        legítima del servicio, no un fallo de red.
        """
        sobre = _sobre_send_bill(
            self.credenciales, nombre_zip, base64.b64encode(contenido_zip).decode("ascii")
        )
        try:
            respuesta = httpx.post(
                self.url,
                content=sobre,
                headers={
                    "Content-Type": "text/xml; charset=utf-8",
                    "SOAPAction": "urn:sendBill",
                },
                timeout=self.tiempo_limite,
            )
        except httpx.HTTPError as error:
            raise ErrorDeEnvio(f"No se pudo contactar a {self.url}: {error}") from error

        return self._leer_respuesta(respuesta, nombre_zip)

    def _leer_respuesta(self, respuesta: httpx.Response, nombre_zip: str) -> RespuestaSunat:
        try:
            sobre = etree.fromstring(respuesta.content)
        except etree.XMLSyntaxError as error:
            raise ErrorDeEnvio(
                f"SUNAT respondió HTTP {respuesta.status_code} con algo que no es XML: "
                f"{respuesta.text[:300]}"
            ) from error

        fallo = sobre.find(f".//{{{NS_SOAP}}}Fault")
        if fallo is not None:
            raise self._como_rechazo(fallo)

        # Un error HTTP sin SOAP Fault no viene de SUNAT sino de la
        # infraestructura (proxy, balanceador, mantenimiento). La página de
        # error suele ser HTML bien formado, así que sin esta comprobación se
        # confundiría con una respuesta legítima sin applicationResponse.
        if respuesta.status_code >= 400:
            raise ErrorDeEnvio(
                f"SUNAT respondió HTTP {respuesta.status_code} sin un SOAP Fault; "
                f"parece un problema del servicio, no del comprobante: "
                f"{respuesta.text[:200]}"
            )

        documento = sobre.find(".//{*}applicationResponse")
        if documento is None or not (documento.text or "").strip():
            raise ErrorDeEnvio(
                f"La respuesta de SUNAT no trae applicationResponse: {respuesta.text[:300]}"
            )
        return RespuestaSunat(
            nombre_zip=f"R-{nombre_zip}",
            contenido_zip=base64.b64decode(documento.text),
        )

    @staticmethod
    def _como_rechazo(fallo: etree._Element) -> RechazoSunat:
        def texto(etiqueta: str) -> str:
            elemento = fallo.find(etiqueta)
            return (elemento.text or "").strip() if elemento is not None else ""

        # El código puede venir como <faultcode>soap-env:Client.NNNN</faultcode>
        # o dentro del detalle, según el tipo de error.
        codigo = texto("detail/{*}message/{*}code") or texto("faultcode")
        if "." in codigo:
            codigo = codigo.rsplit(".", 1)[-1]
        mensaje = texto("detail/{*}message/{*}description") or texto("faultstring")
        return RechazoSunat(codigo=codigo or "desconocido", mensaje=mensaje or "sin detalle")


__all__ = [
    "PASSWORD_BETA",
    "URL_BETA",
    "URL_PRODUCCION",
    "USUARIO_BETA",
    "ClienteSunat",
    "Credenciales",
    "ErrorDeEnvio",
    "RechazoSunat",
    "RespuestaSunat",
]
