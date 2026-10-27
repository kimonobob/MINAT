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
from enum import Enum
from xml.sax.saxutils import escape

import httpx
from lxml import etree

from app.core.config import settings
from app.tributacion.sunat import xml_seguro

NS_SOAP = "http://schemas.xmlsoap.org/soap/envelope/"
NS_SERVICIO = "http://service.sunat.gob.pe"
NS_WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"

URL_BETA = "https://e-beta.sunat.gob.pe/ol-ti-itcpfegem-beta/billService"
URL_PRODUCCION = "https://e-factura.sunat.gob.pe/ol-ti-itcpfegem/billService"

# El servicio de consulta de constancias. Solo existe en producción: beta no
# tiene uno equivalente, así que allá no hay a quién preguntar.
URL_CONSULTA_PRODUCCION = "https://e-factura.sunat.gob.pe/ol-it-wsconscpegem/billConsultService"

USUARIO_BETA = "MODDATOS"
PASSWORD_BETA = "MODDATOS"

# Por defecto sale de la configuración: un envío que tarda más casi
# siempre no va a volver, y mientras tanto retiene un hilo.
TIEMPO_LIMITE = settings.SUNAT_ESPERA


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


class EstadoTicket(str, Enum):
    """statusCode que devuelve getStatus (manual del programador, 2.5)."""

    PROCESADO = "0"
    EN_PROCESO = "98"
    CON_ERRORES = "99"


@dataclass(frozen=True)
class RespuestaTicket:
    """Resultado de consultar un ticket.

    Mientras el estado sea EN_PROCESO no hay CDR todavía. Con PROCESADO o
    CON_ERRORES viene el ZIP de la constancia.
    """

    estado: EstadoTicket
    contenido_zip: bytes | None

    @property
    def listo(self) -> bool:
        return self.estado is not EstadoTicket.EN_PROCESO


@dataclass(frozen=True)
class RespuestaSunat:
    """Lo que devuelve `sendBill`: un ZIP con el CDR dentro."""

    nombre_zip: str
    contenido_zip: bytes


@dataclass(frozen=True)
class RespuestaConsultaCdr:
    """Lo que devuelve `getStatusCdr`.

    Si SUNAT tiene la constancia, viene el ZIP. Si no, solo el código y el
    mensaje: que no la tenga no es un error del servicio, es la respuesta.
    """

    codigo: str
    mensaje: str
    contenido_zip: bytes | None


def _sobre(credenciales: Credenciales, cuerpo: str) -> bytes:
    """Envuelve el cuerpo en el sobre SOAP con la cabecera WS-Security."""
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
  <soapenv:Body>{cuerpo}</soapenv:Body>
</soapenv:Envelope>""".encode()


def _cuerpo_envio(operacion: str, nombre: str, zip_base64: str) -> str:
    return (
        f"<ser:{operacion}>"
        f"<fileName>{escape(nombre)}</fileName>"
        f"<contentFile>{zip_base64}</contentFile>"
        f"</ser:{operacion}>"
    )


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
        respuesta = self._llamar(
            "sendBill",
            _cuerpo_envio("sendBill", nombre_zip, base64.b64encode(contenido_zip).decode("ascii")),
        )
        return self._leer_respuesta(respuesta, nombre_zip)

    def enviar_resumen(self, nombre_zip: str, contenido_zip: bytes) -> str:
        """Invoca `sendSummary` y devuelve el ticket de procesamiento.

        El resumen diario es asíncrono: SUNAT no responde el CDR en el acto
        sino un ticket que se consulta después con `consultar_ticket`.
        """
        respuesta = self._llamar(
            "sendSummary",
            _cuerpo_envio(
                "sendSummary", nombre_zip, base64.b64encode(contenido_zip).decode("ascii")
            ),
        )
        sobre = self._parsear(respuesta)
        self._exigir_sin_fallo(sobre, respuesta)
        ticket = sobre.find(".//{*}ticket")
        if ticket is None or not (ticket.text or "").strip():
            raise ErrorDeEnvio(f"sendSummary no devolvió ticket: {respuesta.text[:300]}")
        return ticket.text.strip()

    def consultar_ticket(self, ticket: str) -> RespuestaTicket:
        """Invoca `getStatus` con el ticket de un envío asíncrono."""
        respuesta = self._llamar(
            "getStatus", f"<ser:getStatus><ticket>{escape(ticket)}</ticket></ser:getStatus>"
        )
        sobre = self._parsear(respuesta)
        self._exigir_sin_fallo(sobre, respuesta)

        codigo = sobre.find(".//{*}statusCode")
        if codigo is None or not (codigo.text or "").strip():
            raise ErrorDeEnvio(f"getStatus no devolvió statusCode: {respuesta.text[:300]}")
        crudo = codigo.text.strip()
        try:
            estado = EstadoTicket(crudo)
        except ValueError as error:
            raise ErrorDeEnvio(f"statusCode desconocido: {crudo!r}") from error

        contenido = sobre.find(".//{*}content")
        datos = (
            base64.b64decode(contenido.text)
            if contenido is not None and (contenido.text or "").strip()
            else None
        )
        return RespuestaTicket(estado=estado, contenido_zip=datos)

    def consultar_cdr(self, tipo: str, serie: str, numero: int) -> RespuestaConsultaCdr:
        """Invoca `getStatusCdr`: pide la constancia de un comprobante ya enviado.

        Es lo que rescata un envío que SUNAT sí recibió pero cuya respuesta
        se perdió en el camino. El cliente tiene que apuntar al servicio de
        consulta (`URL_CONSULTA_PRODUCCION`), no al de envío.
        """
        cuerpo = (
            "<ser:getStatusCdr>"
            f"<rucComprobante>{escape(self.credenciales.ruc)}</rucComprobante>"
            f"<tipoComprobante>{escape(tipo)}</tipoComprobante>"
            f"<serieComprobante>{escape(serie)}</serieComprobante>"
            f"<numeroComprobante>{int(numero)}</numeroComprobante>"
            "</ser:getStatusCdr>"
        )
        respuesta = self._llamar("getStatusCdr", cuerpo)
        sobre = self._parsear(respuesta)
        self._exigir_sin_fallo(sobre, respuesta)

        estado = sobre.find(".//{*}statusCdr")
        if estado is None:
            raise ErrorDeEnvio(f"getStatusCdr no devolvió statusCdr: {respuesta.text[:300]}")

        def texto(etiqueta: str) -> str:
            elemento = estado.find(f"{{*}}{etiqueta}")
            return (elemento.text or "").strip() if elemento is not None else ""

        contenido = texto("content")
        return RespuestaConsultaCdr(
            codigo=texto("statusCode"),
            mensaje=texto("statusMessage"),
            contenido_zip=base64.b64decode(contenido) if contenido else None,
        )

    def _llamar(self, operacion: str, cuerpo: str) -> httpx.Response:
        try:
            return httpx.post(
                self.url,
                content=_sobre(self.credenciales, cuerpo),
                headers={
                    "Content-Type": "text/xml; charset=utf-8",
                    "SOAPAction": f"urn:{operacion}",
                },
                timeout=self.tiempo_limite,
            )
        except httpx.HTTPError as error:
            raise ErrorDeEnvio(f"No se pudo contactar a {self.url}: {error}") from error

    @staticmethod
    def _parsear(respuesta: httpx.Response):
        try:
            return xml_seguro.leer(respuesta.content)
        except etree.XMLSyntaxError as error:
            raise ErrorDeEnvio(
                f"SUNAT respondió HTTP {respuesta.status_code} con algo que no es XML: "
                f"{respuesta.text[:300]}"
            ) from error

    def _exigir_sin_fallo(self, sobre, respuesta: httpx.Response) -> None:
        fallo = sobre.find(f".//{{{NS_SOAP}}}Fault")
        if fallo is not None:
            raise self._como_rechazo(fallo)
        if respuesta.status_code >= 400:
            raise ErrorDeEnvio(
                f"SUNAT respondió HTTP {respuesta.status_code} sin un SOAP Fault; "
                f"parece un problema del servicio, no del comprobante: "
                f"{respuesta.text[:200]}"
            )

    def _leer_respuesta(self, respuesta: httpx.Response, nombre_zip: str) -> RespuestaSunat:
        # Un error HTTP sin SOAP Fault no viene de SUNAT sino de la
        # infraestructura (proxy, balanceador, mantenimiento). La página de
        # error suele ser HTML bien formado, así que sin esa comprobación se
        # confundiría con una respuesta legítima sin applicationResponse.
        sobre = self._parsear(respuesta)
        self._exigir_sin_fallo(sobre, respuesta)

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


def cliente_para(credenciales: Credenciales, url: str):
    """El cliente que corresponde a esa dirección: SUNAT de verdad o la simulada.

    Todo lo que habla con SUNAT pasa por acá, así que el modo simulado no
    tiene que acordarse en cada sitio. La dirección la decide `conexion()`.
    """
    if url.startswith("simulado:"):
        from app.tributacion.sunat.simulado import ClienteSunatSimulado

        return ClienteSunatSimulado(credenciales, url=url)
    return ClienteSunat(credenciales, url=url.split("?", 1)[0])


__all__ = [
    "PASSWORD_BETA",
    "URL_BETA",
    "URL_CONSULTA_PRODUCCION",
    "URL_PRODUCCION",
    "USUARIO_BETA",
    "ClienteSunat",
    "Credenciales",
    "ErrorDeEnvio",
    "EstadoTicket",
    "RechazoSunat",
    "RespuestaConsultaCdr",
    "RespuestaSunat",
    "RespuestaTicket",
    "cliente_para",
]
