"""Lectura de la Constancia de Recepción (CDR) que devuelve SUNAT.

El CDR es un `ApplicationResponse` de UBL 2.0 firmado por SUNAT. Dice si el
comprobante quedó registrado, y con qué advertencias.

Clasificación de códigos, del "Manual del programador" (sección 4.1):

    0             el comprobante fue aceptado sin errores
    0100 - 0999   excepciones propias de SUNAT
    1000 - 1999   excepciones de formato/estructura del contribuyente
    2000 - 3999   errores que generan rechazo
    4000 en adelante   observaciones: NO invalidan el documento

Las excepciones no llegan como CDR sino como SOAP Fault, y significan que el
documento no fue informado. El rechazo sí llega como CDR y significa que el
comprobante no quedó registrado.

Detalle que importa para la caja: en **facturas y sus notas**, un rechazo
deja la numeración *como usada*. Hay que emitir un documento nuevo con otro
correlativo, no reintentar con el mismo. En resúmenes y comunicaciones de
baja, en cambio, se puede reenviar con el mismo nombre de archivo.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

from lxml import etree

from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.sunat import xml_seguro

NS_CBC = "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"
NS_CAC = "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2"

_PATRON_OBSERVACION = re.compile(r"^\s*(\d{4,5})\s*-\s*(.*)$", re.DOTALL)


class ErrorDeCDR(Exception):
    """El CDR no se puede leer: no es un ApplicationResponse o le falta lo básico."""


class TipoRespuesta(str, Enum):
    """Naturaleza del código de retorno, según los rangos de la sección 4.1."""

    ACEPTADO = "aceptado"
    EXCEPCION_SUNAT = "excepcion_sunat"
    EXCEPCION_CONTRIBUYENTE = "excepcion_contribuyente"
    RECHAZO = "rechazo"
    OBSERVACION = "observacion"


class EstadoComprobante(str, Enum):
    """Qué pasó con el comprobante, en términos que la caja entiende."""

    ACEPTADO = "aceptado"
    ACEPTADO_CON_OBSERVACIONES = "aceptado_con_observaciones"
    RECHAZADO = "rechazado"
    # Se emitió y consumió su número, pero el envío no llegó a completarse
    # (SUNAT caída, corte de red). No está informado todavía.
    PENDIENTE = "pendiente"


def clasificar(codigo: str | int) -> TipoRespuesta:
    """Traduce un código de retorno a su tipo según los rangos oficiales."""
    try:
        numero = int(codigo)
    except (TypeError, ValueError) as error:
        raise ErrorDeCDR(f"Código de retorno no numérico: {codigo!r}") from error

    if numero == 0:
        return TipoRespuesta.ACEPTADO
    if 100 <= numero <= 999:
        return TipoRespuesta.EXCEPCION_SUNAT
    if 1000 <= numero <= 1999:
        return TipoRespuesta.EXCEPCION_CONTRIBUYENTE
    if 2000 <= numero <= 3999:
        return TipoRespuesta.RECHAZO
    if numero >= 4000:
        return TipoRespuesta.OBSERVACION
    raise ErrorDeCDR(f"Código de retorno fuera de los rangos conocidos: {codigo}")


def fallo_definitivo(codigo: str | int) -> bool:
    """Si un SOAP Fault de SUNAT dice que el comprobante está MAL.

    True para las excepciones del contribuyente (1000-1999) y los rechazos
    (2000-3999): reenviar lo mismo daría lo mismo, hay que corregir.

    False para todo lo demás, empezando por las excepciones de SUNAT
    (0100-0999: su sistema no pudo, por ejemplo 0109 o 0130). El manual dice
    que en ese caso el documento "no fue informado", no que esté mal: se
    reintenta con el mismo número. Un código que no se entiende también da
    False, porque marcar rechazado algo que quizá no lo está es lo que no
    se puede deshacer.

    Ojo: es la regla para el primer envío. En un REENVÍO, 1033 ("registrado
    previamente") significa que la primera vez sí llegó; eso lo resuelve
    el reintento antes de preguntar acá.
    """
    try:
        tipo = clasificar(codigo)
    except ErrorDeCDR:
        return False
    return tipo in (TipoRespuesta.EXCEPCION_CONTRIBUYENTE, TipoRespuesta.RECHAZO)


# Excepciones de SUNAT (0100-0999) que no se arreglan solas. La mayoría son
# su sistema ocupado y se reintentan; estas hablan del usuario SOL o del
# archivo, y reenviar cada pocos minutos daría lo mismo. Con la clave mal,
# además, cada reenvío es un ingreso fallido que puede trabar al usuario SOL.
# El comprobante sigue pendiente (no fue informado), pero el reintento
# automático lo deja quieto hasta que alguien corrija y apriete "Reintentar".
# Un código que no está acá se sigue reintentando solo: con el plazo
# corriendo, insistir de más es menos grave que dejar de insistir.
CREDENCIALES_SOL = frozenset(
    {
        "0101",  # el encabezado de seguridad es incorrecto
        "0102",  # usuario o contraseña incorrectos
        "0103",  # el usuario no existe
        "0104",  # la clave es incorrecta
        "0105",  # el usuario no está activo
        "0106",  # el usuario no es válido
        "0111",  # no tiene el perfil para enviar comprobantes electrónicos
        "0112",  # el usuario debe ser secundario
        "0113",  # el usuario no está afiliado a factura electrónica
        "0154",  # el RUC del archivo no es el del usuario
    }
)
ARCHIVO_ILEGIBLE = frozenset(
    {
        "0151",  # el nombre del ZIP es incorrecto
        "0152",  # un resumen no se manda por este método
        "0153",  # un lote no se manda por este método
        "0155",  # el ZIP está vacío
        "0156",  # el ZIP está corrupto
        "0157",  # el ZIP no tiene comprobantes
        "0158",  # el ZIP tiene demasiados comprobantes
        "0159",  # el nombre del XML es incorrecto
        "0160",  # el XML está vacío
        "0161",  # el nombre del XML no coincide con el del ZIP
        "0300",  # no se encontró la raíz del XML
        "0301",  # la raíz del XML no está definida
        "0302",  # el tipo de comprobante no está registrado
        "0305",  # SUNAT no puede procesar el XML
        "0306",  # SUNAT no puede leer (parsear) el XML
    }
)


def _cuatro_cifras(codigo: str | int | None) -> str | None:
    if codigo is None:
        return None
    texto = str(codigo).strip()
    return texto.zfill(4) if texto.isdigit() else texto


def requiere_revision(codigo: str | int | None) -> bool:
    """Si un pendiente con este código necesita que alguien corrija algo antes de reenviarlo."""
    texto = _cuatro_cifras(codigo)
    return texto in CREDENCIALES_SOL or texto in ARCHIVO_ILEGIBLE


def es_de_credenciales(codigo: str | int | None) -> bool:
    """Si SUNAT rechazó al usuario SOL: vale para todo el negocio, no para un comprobante."""
    return _cuatro_cifras(codigo) in CREDENCIALES_SOL


@dataclass(frozen=True)
class Observacion:
    """Advertencia que no invalida el comprobante (código 4000 en adelante)."""

    codigo: str
    descripcion: str

    @classmethod
    def desde_nota(cls, nota: str) -> Observacion:
        coincidencia = _PATRON_OBSERVACION.match(nota or "")
        if not coincidencia:
            return cls(codigo="", descripcion=(nota or "").strip())
        return cls(codigo=coincidencia.group(1), descripcion=coincidencia.group(2).strip())


@dataclass(frozen=True)
class ConstanciaRecepcion:
    """Lo que SUNAT respondió sobre un comprobante."""

    codigo: str
    descripcion: str
    comprobante: str
    ruc_emisor: str
    fecha_respuesta: str
    hora_respuesta: str
    observaciones: list[Observacion] = field(default_factory=list)

    @property
    def tipo(self) -> TipoRespuesta:
        return clasificar(self.codigo)

    @property
    def estado(self) -> EstadoComprobante:
        if self.tipo is not TipoRespuesta.ACEPTADO:
            return EstadoComprobante.RECHAZADO
        if self.observaciones:
            return EstadoComprobante.ACEPTADO_CON_OBSERVACIONES
        return EstadoComprobante.ACEPTADO

    @property
    def aceptado(self) -> bool:
        """True si el comprobante quedó registrado, con o sin advertencias."""
        return self.estado is not EstadoComprobante.RECHAZADO

    def consume_numeracion(self, tipo: TipoComprobante) -> bool:
        """Si es True, hay que reemitir con OTRO correlativo.

        En facturas y sus notas un rechazo deja el número como utilizado
        (manual del programador, 4.1). Reintentar con el mismo correlativo
        produciría un segundo rechazo.
        """
        return not self.aceptado and tipo is TipoComprobante.FACTURA

    def resumen(self) -> str:
        """Una línea para el log o la pantalla de caja."""
        detalle = f"[{self.codigo}] {self.descripcion}"
        if self.observaciones:
            detalle += f" ({len(self.observaciones)} observaciones)"
        return detalle


def _texto(elemento, ruta: str) -> str:
    encontrado = elemento.find(ruta)
    return (encontrado.text or "").strip() if encontrado is not None else ""


def leer_cdr(xml: bytes | str) -> ConstanciaRecepcion:
    """Interpreta el XML de la constancia devuelta por SUNAT."""
    crudo = xml.encode("ISO-8859-1") if isinstance(xml, str) else xml
    try:
        documento = xml_seguro.leer(crudo)
    except etree.XMLSyntaxError as error:
        raise ErrorDeCDR("El CDR no es XML válido") from error

    if not documento.tag.endswith("ApplicationResponse"):
        raise ErrorDeCDR(f"Se esperaba un ApplicationResponse y llegó {documento.tag!r}")

    respuesta = documento.find(f".//{{{NS_CAC}}}DocumentResponse/{{{NS_CAC}}}Response")
    if respuesta is None:
        raise ErrorDeCDR("El CDR no trae cac:DocumentResponse/cac:Response")

    codigo = _texto(respuesta, f"{{{NS_CBC}}}ResponseCode")
    if not codigo:
        raise ErrorDeCDR("El CDR no trae cbc:ResponseCode")

    observaciones = [
        Observacion.desde_nota(nota.text)
        for nota in respuesta.findall(f"{{{NS_CBC}}}Note")
        if (nota.text or "").strip()
    ]

    receptor = documento.find(f".//{{{NS_CAC}}}ReceiverParty/{{{NS_CAC}}}PartyIdentification")
    return ConstanciaRecepcion(
        codigo=codigo,
        descripcion=_texto(respuesta, f"{{{NS_CBC}}}Description"),
        comprobante=_texto(respuesta, f"{{{NS_CBC}}}ReferenceID"),
        ruc_emisor=_texto(receptor, f"{{{NS_CBC}}}ID") if receptor is not None else "",
        fecha_respuesta=_texto(documento, f"{{{NS_CBC}}}ResponseDate"),
        hora_respuesta=_texto(documento, f"{{{NS_CBC}}}ResponseTime"),
        observaciones=observaciones,
    )


# --- de quién es la constancia ---------------------------------------------
#
# Una constancia solo vale para el documento del que habla. Anotarla en otro
# daría por aceptado algo que SUNAT no aceptó, o con el código de otro. Nunca
# debería pasar, pero si pasa (una respuesta cruzada, un archivo equivocado,
# lo que dejaron unas pruebas en una carpeta real) tiene que verse, no
# anotarse en silencio.

# El XML de la constancia se llama como lo que se envió, con "R-" delante:
# R-20123456789-01-F001-00000001.xml. Es el único sitio que dice el TIPO:
# la referencia trae solo serie y número, y una boleta B001-1 y su nota de
# crédito B001-1 pueden existir a la vez.
_NOMBRE_DE_CONSTANCIA = re.compile(
    r"^R-(?P<ruc>\d{11})-(?P<tipo>\d{2})-(?P<serie>[A-Z0-9]{4})-(?P<numero>\d{1,8})\.xml$",
    re.IGNORECASE,
)


def _ruc_de(constancia: ConstanciaRecepcion) -> str:
    """El RUC del emisor que nombra la constancia, sin prefijos de tipo."""
    return constancia.ruc_emisor.strip().rpartition("-")[2]


def _discrepancia_de_ruc(constancia: ConstanciaRecepcion, ruc: str) -> str | None:
    del_cdr = _ruc_de(constancia)
    if not del_cdr:
        return "no dice de qué RUC es"
    if del_cdr != ruc:
        return f"es del RUC {del_cdr}"
    return None


def discrepancia_de_comprobante(
    constancia: ConstanciaRecepcion,
    nombre_xml: str | None,
    *,
    ruc: str,
    tipo: str,
    serie: str,
    numero: int,
) -> str | None:
    """Por qué la constancia NO es de ese comprobante; None si lo es.

    Se exige el RUC y la serie y el número de la referencia: una constancia
    que no dice de qué es no se da por buena. El tipo se compara cuando el
    nombre del XML lo trae, que en las de SUNAT es siempre. El número se
    compara como número: SUNAT puede devolver "B001-1" por "B001-00000001".
    """
    motivo = _discrepancia_de_ruc(constancia, ruc)
    if motivo:
        return motivo
    referencia = constancia.comprobante.strip()
    if not referencia:
        return "no dice de qué comprobante es"
    de_serie, _, de_numero = referencia.rpartition("-")
    try:
        mismo = de_serie.upper() == serie.upper() and int(de_numero) == numero
    except ValueError:
        mismo = False
    if not mismo:
        return f"es de {referencia}"

    nombre = (nombre_xml or "").replace("\\", "/").rpartition("/")[2]
    partes = _NOMBRE_DE_CONSTANCIA.match(nombre)
    if partes and (
        partes["ruc"] != ruc
        or partes["tipo"] != tipo
        or partes["serie"].upper() != serie.upper()
        or int(partes["numero"]) != numero
    ):
        return f"su archivo es {nombre}"
    return None


def discrepancia_de_resumen(
    constancia: ConstanciaRecepcion, *, ruc: str, identificador: str
) -> str | None:
    """Por qué la constancia NO es de ese resumen diario; None si lo es."""
    motivo = _discrepancia_de_ruc(constancia, ruc)
    if motivo:
        return motivo
    referencia = constancia.comprobante.strip()
    if not referencia:
        return "no dice de qué resumen es"
    if referencia.upper() != identificador.strip().upper():
        return f"es de {referencia}"
    return None


__all__ = [
    "ARCHIVO_ILEGIBLE",
    "CREDENCIALES_SOL",
    "ConstanciaRecepcion",
    "ErrorDeCDR",
    "EstadoComprobante",
    "Observacion",
    "TipoRespuesta",
    "clasificar",
    "discrepancia_de_comprobante",
    "discrepancia_de_resumen",
    "es_de_credenciales",
    "fallo_definitivo",
    "leer_cdr",
    "requiere_revision",
]
