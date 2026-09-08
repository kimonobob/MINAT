"""Consultar un RUC y traer los datos del contribuyente.

Sirve para una cosa concreta: que dar de alta una pollería sea escribir su
RUC y confirmar, en vez de copiar a mano una razón social de un papel — que
es donde se cuela el error que después SUNAT rechaza.

Tres decisiones que definen cómo se comporta:

1. **El RUC se valida antes de consultar.** El dígito verificador es
   gratis y local; gastar una llamada al proveedor para descubrir que
   alguien tecleó mal es pagar por un error propio.

2. **Lo consultado se guarda.** La segunda vez que se pregunta por el mismo
   RUC sale de la base. Los proveedores cobran por llamada, la razón social
   de una empresa no cambia de un día para otro, y así el alta sigue
   funcionando aunque el servicio esté caído.

3. **Nunca bloquea el alta.** Si no hay proveedor configurado, si no
   responde o si el RUC no está, se dice y se sigue: los datos se escriben
   a mano. Un alta que depende de un tercero es un alta que se cae cuando
   ese tercero se cae.

Sobre el proveedor: SUNAT no publica una API libre para esto. Lo que hay
son servicios que consultan por ti (apis.net.pe, apisperu y similares), que
piden un token. La dirección y el token salen de la configuración, así que
cambiar de proveedor —o dejar de usar uno— no toca este código.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime

import httpx
from sqlalchemy import DateTime, String, Text
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.config import settings
from app.core.database import Base
from app.core.registro import obtener
from app.negocios.alta import ErrorDeAlta, validar_ruc
from app.tributacion.domain.tiempo import ahora_peru_naive

registro = obtener("padron")

TIEMPO_LIMITE = 8.0


class ErrorDeConsulta(Exception):
    """No se pudo traer el RUC. Nunca impide dar de alta a mano."""


@dataclass(frozen=True)
class Contribuyente:
    """Lo que hace falta para llenar el alta, y nada más."""

    ruc: str
    razon_social: str
    nombre_comercial: str = ""
    direccion: str = ""
    ubigeo: str = ""
    departamento: str = ""
    provincia: str = ""
    distrito: str = ""
    estado: str = ""
    condicion: str = ""
    tipo: str = ""
    actividad_economica: str = ""

    @property
    def puede_emitir(self) -> bool:
        """Un contribuyente de baja o no habido no debería estar emitiendo.

        No se bloquea el alta por esto —el dato puede estar desactualizado y
        el dueño sabrá su situación mejor que un proveedor— pero se avisa.
        """
        return self.estado.upper().startswith("ACTIVO") and "NO HABIDO" not in (
            self.condicion.upper()
        )


class RucConsultado(Base):
    """Lo que ya se preguntó alguna vez, para no volver a pagarlo."""

    __tablename__ = "ruc_consultados"

    ruc: Mapped[str] = mapped_column(String(11), primary_key=True)
    consultado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    datos_json: Mapped[str] = mapped_column(Text)


def hay_proveedor() -> bool:
    return bool(settings.MINAT_RUC_API_URL)


def consultar(sesion: Session, ruc: str, refrescar: bool = False) -> Contribuyente:
    """Devuelve los datos del contribuyente. Levanta si no se pudo."""
    try:
        limpio = validar_ruc(ruc)
    except ErrorDeAlta as error:
        raise ErrorDeConsulta(str(error)) from error

    if not refrescar:
        guardado = sesion.get(RucConsultado, limpio)
        if guardado is not None:
            return Contribuyente(**json.loads(guardado.datos_json))

    if not hay_proveedor():
        raise ErrorDeConsulta(
            "No hay servicio de consulta de RUC configurado. Escribe los datos a mano, "
            "o pon MINAT_RUC_API_URL y MINAT_RUC_API_TOKEN en el .env."
        )

    contribuyente = _preguntar_al_proveedor(limpio)
    _guardar(sesion, contribuyente)
    return contribuyente


def _preguntar_al_proveedor(ruc: str) -> Contribuyente:
    url = settings.MINAT_RUC_API_URL.replace("{ruc}", ruc)
    if "{ruc}" not in settings.MINAT_RUC_API_URL:
        url = f"{settings.MINAT_RUC_API_URL.rstrip('/')}?numero={ruc}"

    cabeceras = {"Accept": "application/json"}
    if settings.MINAT_RUC_API_TOKEN:
        cabeceras["Authorization"] = f"Bearer {settings.MINAT_RUC_API_TOKEN}"

    try:
        respuesta = httpx.get(url, headers=cabeceras, timeout=TIEMPO_LIMITE)
    except httpx.HTTPError as error:
        registro.warning("El servicio de RUC no respondió: %s", error)
        raise ErrorDeConsulta(
            "El servicio de consulta no respondió. Escribe los datos a mano."
        ) from error

    if respuesta.status_code == 404:
        raise ErrorDeConsulta(f"El RUC {ruc} no figura en el padrón.")
    if respuesta.status_code in (401, 403):
        raise ErrorDeConsulta(
            "El servicio de consulta rechazó el token. Revisa MINAT_RUC_API_TOKEN."
        )
    if respuesta.status_code >= 400:
        raise ErrorDeConsulta(f"El servicio de consulta respondió {respuesta.status_code}.")

    try:
        return _interpretar(ruc, respuesta.json())
    except (ValueError, KeyError, TypeError) as error:
        registro.warning("Respuesta inesperada del servicio de RUC: %s", error)
        raise ErrorDeConsulta("El servicio devolvió algo que no se pudo leer.") from error


# Cada proveedor nombra los campos a su manera. En vez de atarse a uno, se
# aceptan los nombres que usan los habituales: cambiar de servicio no
# debería obligar a tocar código.
_ALIAS = {
    "razon_social": ("razonSocial", "razon_social", "nombre", "name"),
    "nombre_comercial": ("nombreComercial", "nombre_comercial", "tradeName"),
    "direccion": ("direccion", "direccion_completa", "address", "domicilioFiscal"),
    "ubigeo": ("ubigeo", "ubigeo_sunat", "district_code"),
    "departamento": ("departamento", "department"),
    "provincia": ("provincia", "province"),
    "distrito": ("distrito", "district"),
    "estado": ("estado", "estadoContribuyente", "status"),
    "condicion": ("condicion", "condicionDomicilio", "condition"),
    "tipo": ("tipo", "tipoContribuyente"),
    "actividad_economica": ("actividad_economica", "actividadEconomica", "ciiu"),
}

# De la actividad económica al segmento de MINAT.
#
# El segmento decide el perfil del negocio, no una rama del código, así que
# equivocarse no rompe nada: es una sugerencia para no tener que elegir a
# mano lo que el padrón ya dice.
_SEGMENTO_POR_ACTIVIDAD = (
    ("restaurante", ("RESTAURANT", "COMIDA", "BEBIDAS", "CATERING", "HOTEL", "ALOJAMIENTO")),
    ("bodega", ("BODEGA", "ABARROTE", "MINORISTA DE ALIMENTOS", "VENTA AL POR MENOR DE ALIMENTOS")),
    ("tienda", ("VENTA AL POR MENOR", "COMERCIO AL POR MENOR", "VENTA AL POR MAYOR")),
)


def segmento_sugerido(actividad: str) -> str:
    """Qué segmento propone el padrón. `servicios` cuando no encaja en nada."""
    texto = (actividad or "").upper()
    for segmento, pistas in _SEGMENTO_POR_ACTIVIDAD:
        if any(p in texto for p in pistas):
            return segmento
    return "servicios"


def _interpretar(ruc: str, cuerpo: dict) -> Contribuyente:
    datos = cuerpo.get("data") if isinstance(cuerpo.get("data"), dict) else cuerpo
    valores = {}
    for campo, nombres in _ALIAS.items():
        for nombre in nombres:
            valor = datos.get(nombre)
            if valor:
                valores[campo] = str(valor).strip()
                break
    if not valores.get("razon_social"):
        raise ValueError("la respuesta no trae razón social")
    return Contribuyente(ruc=ruc, **valores)


def _guardar(sesion: Session, contribuyente: Contribuyente) -> None:
    fila = sesion.get(RucConsultado, contribuyente.ruc)
    crudo = json.dumps(asdict(contribuyente), ensure_ascii=False)
    if fila is None:
        sesion.add(RucConsultado(ruc=contribuyente.ruc, datos_json=crudo))
    else:
        fila.datos_json = crudo
        fila.consultado_en = ahora_peru_naive()
    sesion.commit()


__all__ = [
    "Contribuyente",
    "ErrorDeConsulta",
    "RucConsultado",
    "consultar",
    "hay_proveedor",
    "segmento_sugerido",
]
