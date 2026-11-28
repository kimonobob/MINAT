"""A nombre de quién se emite: buscar por DNI o por RUC desde la caja.

Un comprobante lleva el nombre del cliente, y hoy lo teclea el cajero con la
cola esperando. Eso produce dos cosas: demora, y un nombre mal escrito que
después no se puede corregir sin una nota de crédito.

Esto lo resuelve del único modo que no expone nada: **la caja le pregunta a
MINAT, no al proveedor**. El token del servicio vive en el servidor y no
baja nunca al navegador — si la caja consultara directo, cualquiera que abra
las herramientas del navegador se lleva el token y consume la cuenta.

De paso, lo consultado se guarda una vez y sirve para todos los negocios:
el mismo DNI preguntado en el negocio no se vuelve a pagar en la pollería.

Tres reglas, iguales que en el padrón de RUC:

1. **El documento se valida antes de consultar.** Ocho dígitos para el DNI,
   dígito verificador para el RUC. Descubrir un tecleo malo con una llamada
   pagada es pagar por un error propio.
2. **Nunca bloquea la venta.** Si no hay proveedor, si no responde o si el
   documento no figura, se dice y se sigue: el nombre se escribe a mano.
   Una caja que no puede cobrar porque un tercero está caído es peor que
   una caja sin esta comodidad.
3. **Lo consultado se guarda.** Un nombre no cambia de un día para otro.

Sobre los datos: acá se guarda el nombre asociado a un documento de
identidad, que es exactamente lo que el negocio ya está obligado a poner en
el comprobante y a conservar. No se guarda nada más de lo que devuelva el
proveedor.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime

import httpx
from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import settings
from app.core.database import Base
from app.core.registro import obtener
from app.negocios.alta import ErrorDeAlta, validar_ruc
from app.negocios.padron import ErrorDeConsulta
from app.negocios.padron import consultar as consultar_ruc
from app.tributacion.domain.enums import TipoDocumentoIdentidad
from app.tributacion.domain.tiempo import ahora_peru_naive

registro = obtener("identidad")

TIEMPO_LIMITE = 8.0
LARGO_DNI = 8


@dataclass(frozen=True)
class Identidad:
    """A nombre de quién se emite, sea persona o empresa."""

    tipo_documento: TipoDocumentoIdentidad
    numero: str
    nombre: str
    # Solo cuando el documento es un RUC y el padrón lo trae.
    direccion: str = ""
    estado: str = ""
    condicion: str = ""

    def como_dict(self) -> dict:
        return {
            "encontrado": True,
            "tipo_documento": self.tipo_documento.value,
            "numero": self.numero,
            "nombre": self.nombre,
            "direccion": self.direccion,
            "estado": self.estado,
            "condicion": self.condicion,
        }


class DniConsultado(Base):
    """Lo ya preguntado. Un nombre no cambia de un día para otro."""

    __tablename__ = "dni_consultados"

    numero: Mapped[str] = mapped_column(String(8), primary_key=True)
    consultado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    datos_json: Mapped[str] = mapped_column(Text)


def hay_proveedor_dni() -> bool:
    return bool(settings.MINAT_DNI_API_URL)


def validar_dni(numero: str) -> str:
    """Ocho dígitos. El DNI no lleva dígito verificador que se pueda comprobar."""
    limpio = re.sub(r"\D", "", numero or "")
    if len(limpio) != LARGO_DNI:
        raise ErrorDeConsulta(f"Un DNI tiene {LARGO_DNI} dígitos; '{numero}' tiene {len(limpio)}.")
    return limpio


def consultar(sesion: Session, tipo: TipoDocumentoIdentidad, numero: str) -> Identidad:
    """El nombre que corresponde a ese documento.

    Levanta `ErrorDeConsulta` si no se pudo. Quien llama decide qué hacer;
    en la caja eso es decirlo y dejar escribir el nombre a mano.
    """
    if tipo is TipoDocumentoIdentidad.DNI:
        return _por_dni(sesion, numero)
    if tipo is TipoDocumentoIdentidad.RUC:
        return _por_ruc(sesion, numero)
    raise ErrorDeConsulta(
        "Solo se pueden buscar el DNI y el RUC. Para carné de extranjería o "
        "pasaporte, el nombre se escribe a mano."
    )


def _por_ruc(sesion: Session, numero: str) -> Identidad:
    try:
        validar_ruc(numero)
    except ErrorDeAlta as error:
        raise ErrorDeConsulta(str(error)) from error

    contribuyente = consultar_ruc(sesion, numero)
    return Identidad(
        tipo_documento=TipoDocumentoIdentidad.RUC,
        numero=contribuyente.ruc,
        nombre=contribuyente.razon_social,
        direccion=contribuyente.direccion,
        estado=contribuyente.estado,
        condicion=contribuyente.condicion,
    )


def _por_dni(sesion: Session, numero: str) -> Identidad:
    limpio = validar_dni(numero)

    guardado = sesion.get(DniConsultado, limpio)
    if guardado is not None:
        return Identidad(
            tipo_documento=TipoDocumentoIdentidad.DNI,
            numero=limpio,
            nombre=json.loads(guardado.datos_json)["nombre"],
        )

    if not hay_proveedor_dni():
        raise ErrorDeConsulta(
            "No hay servicio de consulta de DNI configurado. Escribe el nombre a mano, "
            "o pon MINAT_DNI_API_URL en el .env."
        )

    nombre = _preguntar_al_proveedor(limpio)
    _guardar(sesion, limpio, nombre)
    return Identidad(tipo_documento=TipoDocumentoIdentidad.DNI, numero=limpio, nombre=nombre)


# Cada proveedor nombra los campos a su manera. Primero se busca el nombre
# ya armado; si no viene, se compone de las piezas.
_ALIAS_COMPLETO = ("full_name", "nombre_completo", "nombreCompleto", "nombres_apellidos")
_ALIAS_NOMBRES = ("first_name", "nombres", "nombre")
_ALIAS_PATERNO = ("first_last_name", "apellido_paterno", "apellidoPaterno")
_ALIAS_MATERNO = ("second_last_name", "apellido_materno", "apellidoMaterno")


def _preguntar_al_proveedor(dni: str) -> str:
    plantilla = settings.MINAT_DNI_API_URL
    if "{dni}" in plantilla:
        url = plantilla.replace("{dni}", dni)
    else:
        url = plantilla.rstrip("/") + "?numero=" + dni

    cabeceras = {"Accept": "application/json"}
    token = settings.MINAT_DNI_API_TOKEN or settings.MINAT_RUC_API_TOKEN
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"

    try:
        respuesta = httpx.get(url, headers=cabeceras, timeout=TIEMPO_LIMITE)
    except httpx.HTTPError as error:
        registro.warning("El servicio de DNI no respondió: %s", error)
        raise ErrorDeConsulta(
            "El servicio de consulta no respondió. Escribe el nombre a mano."
        ) from error

    if respuesta.status_code == 404:
        raise ErrorDeConsulta(f"El DNI {dni} no figura en el padrón.")
    if respuesta.status_code in (401, 403):
        raise ErrorDeConsulta("El servicio de consulta rechazó el token. Revisa el .env.")
    if respuesta.status_code == 429:
        raise ErrorDeConsulta("El servicio de consulta está saturado. Escribe el nombre a mano.")
    if respuesta.status_code >= 400:
        raise ErrorDeConsulta(f"El servicio de consulta respondió {respuesta.status_code}.")

    try:
        return _interpretar(respuesta.json())
    except (ValueError, KeyError, TypeError) as error:
        registro.warning("Respuesta inesperada del servicio de DNI: %s", error)
        raise ErrorDeConsulta("El servicio devolvió algo que no se pudo leer.") from error


def _interpretar(cuerpo: dict) -> str:
    datos = cuerpo.get("data") if isinstance(cuerpo.get("data"), dict) else cuerpo
    if not isinstance(datos, dict):
        raise ValueError("la respuesta no es un objeto")

    completo = _primero(datos, _ALIAS_COMPLETO)
    if completo:
        return completo

    # Sin el nombre armado, se compone en el orden del comprobante:
    # apellidos y después nombres, que es como figura el titular.
    piezas = [
        _primero(datos, _ALIAS_PATERNO),
        _primero(datos, _ALIAS_MATERNO),
        _primero(datos, _ALIAS_NOMBRES),
    ]
    armado = " ".join(p for p in piezas if p)
    if not armado:
        raise ValueError("la respuesta no trae ningún nombre")
    return armado


def _primero(datos: dict, nombres: tuple[str, ...]) -> str:
    for nombre in nombres:
        valor = datos.get(nombre)
        if valor:
            return " ".join(str(valor).split()).upper()
    return ""


def _guardar(sesion: Session, dni: str, nombre: str) -> None:
    crudo = json.dumps({"nombre": nombre}, ensure_ascii=False)
    fila = sesion.get(DniConsultado, dni)
    if fila is None:
        sesion.add(DniConsultado(numero=dni, datos_json=crudo))
    else:
        fila.datos_json = crudo
        fila.consultado_en = ahora_peru_naive()
    sesion.commit()


__all__ = [
    "DniConsultado",
    "ErrorDeConsulta",
    "Identidad",
    "consultar",
    "hay_proveedor_dni",
    "validar_dni",
]
