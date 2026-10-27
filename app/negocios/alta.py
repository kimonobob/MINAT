"""Dar de alta un negocio: las comprobaciones antes de aceptarlo.

Un alta mal hecha no falla en el alta: falla el primer sábado, con el local
lleno, cuando SUNAT rechaza todo y nadie sabe por qué. Por eso acá se
comprueba lo que se puede comprobar, y se comprueba antes de guardar nada.

Tres cosas, en orden de lo que más cuesta descubrir después:

1. **El RUC es un RUC.** No solo once dígitos: lleva dígito verificador, y
   validarlo atrapa el error de tipeo en el sitio donde se cometió. Un RUC
   mal escrito se descubre normalmente con el primer rechazo de SUNAT.

2. **El certificado abre con esa contraseña.** Si no abre, el negocio
   queda dado de alta y sin poder emitir, que es peor que no darlo de alta.

3. **El certificado es de ESE RUC.** La más importante y la que nadie
   revisa. Un `.pfx` a nombre de otro contribuyente se instala sin quejarse
   y hace que SUNAT rechace absolutamente todo. Con veinte clientes y
   veinte archivos, confundir dos es cuestión de tiempo.

Y una que no bloquea pero avisa: si el certificado ya venció, o le quedan
pocos días, se dice en el momento del alta y no cuando deje de funcionar.
"""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.firma import CertificadoDigital, ErrorDeFirma


def carpeta_de_certificados() -> Path:
    """Dónde queda el .pfx de cada negocio (configurable con MINAT_ALMACEN)."""
    from app.tributacion.almacen import carpeta

    return carpeta("certificates")


# Un .pfx de verdad pesa unos pocos KB. El tope está para que un archivo
# equivocado —un PDF, una foto— no llegue a intentar abrirse.
MAXIMO_BYTES = 512 * 1024

# Los dos primeros dígitos dicen qué es el contribuyente. Fuera de estos,
# no es un RUC: es un número de once cifras.
PREFIJOS_VALIDOS = ("10", "15", "16", "17", "20")

# Pesos del dígito verificador del RUC (módulo 11).
_PESOS = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)

DIAS_AVISO_VENCIMIENTO = 60


class ErrorDeAlta(Exception):
    """Algo del alta no cuadra y hay que corregirlo antes de guardar."""


def validar_ruc(ruc: str) -> str:
    """Comprueba que el RUC sea un RUC, no once dígitos cualesquiera.

    El dígito verificador es lo que convierte esto en una comprobación de
    verdad: por ejemplo, un `20601234568` en vez de `20601234567` pasa, se da de
    alta el negocio, y el error aparece recién cuando SUNAT rechaza el
    primer comprobante — con el local trabajando.
    """
    limpio = re.sub(r"\D", "", ruc or "")
    if len(limpio) != 11:
        raise ErrorDeAlta(f"Un RUC tiene 11 dígitos; '{ruc}' tiene {len(limpio)}.")
    if limpio[:2] not in PREFIJOS_VALIDOS:
        raise ErrorDeAlta(
            f"'{limpio}' no empieza como un RUC: los dos primeros dígitos deben ser "
            + ", ".join(PREFIJOS_VALIDOS)
            + "."
        )
    suma = sum(int(d) * p for d, p in zip(limpio[:10], _PESOS, strict=True))
    resto = 11 - (suma % 11)
    esperado = {10: 0, 11: 1}.get(resto, resto)
    if int(limpio[10]) != esperado:
        raise ErrorDeAlta(
            f"El RUC '{limpio}' no pasa la verificación: el último dígito debería ser "
            f"{esperado}. Revisa que esté bien copiado."
        )
    return limpio


@dataclass(frozen=True)
class CertificadoRevisado:
    """Un certificado que ya se abrió y se comprobó contra su RUC."""

    contenido: bytes
    titular: str
    vence_el: date
    dias_restantes: int

    @property
    def vencido(self) -> bool:
        return self.dias_restantes < 0

    @property
    def por_vencer(self) -> bool:
        return 0 <= self.dias_restantes <= DIAS_AVISO_VENCIMIENTO


def revisar_certificado(
    contenido_base64: str, password: str, ruc: str, hoy: date | None = None
) -> CertificadoRevisado:
    """Abre el certificado y comprueba que sea de ese contribuyente.

    Se hace en memoria, antes de escribir nada en disco: un certificado que
    no sirve no debería llegar a guardarse ni a ocupar el nombre de archivo
    de ese RUC.
    """
    try:
        crudo = base64.b64decode(contenido_base64, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ErrorDeAlta("El certificado no llegó en base64 válido.") from error

    if not crudo:
        raise ErrorDeAlta("El certificado llegó vacío.")
    if len(crudo) > MAXIMO_BYTES:
        raise ErrorDeAlta(
            f"El archivo pesa {len(crudo) // 1024} KB. Un certificado .pfx pesa unos pocos: "
            "¿seguro que es el archivo correcto?"
        )

    # Se escribe en un temporal porque `desde_pfx` lee de una ruta. Se borra
    # siempre, aunque falle: un .pfx suelto en el temporal del sistema es
    # una llave privada suelta.
    import os
    import tempfile

    # `mkstemp` devuelve el descriptor ABIERTO. En Windows eso impide borrar
    # el archivo después, así que se cierra antes de escribir sobre él.
    descriptor, camino = tempfile.mkstemp(suffix=".pfx")
    os.close(descriptor)
    temporal = Path(camino)
    try:
        temporal.write_bytes(crudo)
        try:
            certificado = CertificadoDigital.desde_pfx(temporal, password or None)
        except ErrorDeFirma as error:
            raise ErrorDeAlta(
                "No se pudo abrir el certificado. Casi siempre es la contraseña; "
                "si no, revisa que el archivo sea .pfx o .p12 y no esté dañado."
            ) from error
    finally:
        temporal.unlink(missing_ok=True)

    sujeto = _sujeto(certificado)
    if not any(ruc in re.sub(r"\D", "", valor) for valor in sujeto.values()):
        titular = certificado.titular or "sin nombre"
        raise ErrorDeAlta(
            f"El certificado no es del RUC {ruc}: está emitido a «{titular}» "
            f"({_resumen_del_sujeto(sujeto)}). Instalarlo igual haría que SUNAT "
            "rechace todo lo que emita este negocio."
        )
    titular = certificado.titular or ""

    jornada = hoy or fecha_emision_peru()
    return CertificadoRevisado(
        contenido=crudo,
        titular=titular,
        vence_el=certificado.vence_el,
        dias_restantes=(certificado.vence_el - jornada).days,
    )


def _sujeto(certificado: CertificadoDigital) -> dict[str, str]:
    """Todos los campos del sujeto del certificado, por nombre.

    El RUC no vive siempre en el mismo sitio: unas entidades lo ponen en la
    unidad organizativa, otras en el número de serie del sujeto, otras
    dentro del nombre común. Buscarlo solo en uno haría que un certificado
    perfectamente válido se rechazara según quién lo emitió.
    """
    campos: dict[str, str] = {}
    for atributo in certificado.certificado.subject:
        nombre = atributo.oid._name or atributo.oid.dotted_string
        campos[nombre] = str(atributo.value)
    return campos


def _resumen_del_sujeto(sujeto: dict[str, str]) -> str:
    """Para el mensaje de error: qué RUC trae el archivo, si trae alguno."""
    encontrados = {d for valor in sujeto.values() for d in re.findall(r"\b\d{11}\b", valor)}
    if encontrados:
        return "el archivo es del RUC " + ", ".join(sorted(encontrados))
    return "el archivo no declara ningún RUC"


def guardar_certificado(revisado: CertificadoRevisado, ruc: str) -> Path:
    """Deja el .pfx en su sitio, con el RUC por nombre.

    Un archivo por contribuyente y nunca compartido. El nombre es el RUC
    justamente para que no haya forma de confundirse al mirar la carpeta.
    """
    destino = carpeta_de_certificados() / f"{ruc}.pfx"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(revisado.contenido)
    return destino


__all__ = [
    "CertificadoRevisado",
    "ErrorDeAlta",
    "carpeta_de_certificados",
    "guardar_certificado",
    "revisar_certificado",
    "validar_ruc",
]
