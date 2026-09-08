"""Cómo se ve el papel que el negocio le entrega al cliente.

El comprobante electrónico es el XML. Esto es su **representación impresa**,
y ahí hay dos clases de contenido que conviene no confundir nunca:

**Lo que manda la ley** — la denominación («BOLETA DE VENTA ELECTRONICA»),
el RUC del emisor, la serie y el número, el detalle de lo vendido, el
desglose del IGV, el importe en letras, el valor resumen y el código QR
(RS 007-99 art. 8 y RS 097-2012 anexo 6). Eso no se edita. No porque sea
difícil, sino porque un ticket al que le falta el QR o el valor resumen deja
de ser una representación válida del comprobante, y el negocio se queda sin
poder acreditar lo que emitió.

**Lo que es del negocio** — su logo, su teléfono, en qué sucursal se vendió,
«¡Gracias por su visita!», el aviso del libro de reclamaciones, su cuenta de
Instagram. Nada de eso tiene efecto tributario y todo cambia de un local a
otro. Eso es lo que vive acá.

Por eso la plantilla solo sabe **agregar**: no existe forma de apagar un
campo obligatorio. Un negocio puede poner lo que quiera arriba y abajo, y el
cuerpo legal del ticket sale igual siempre.

Y una cosa que sí es física: el ancho del papel. Una ticketera de 58 mm
entra 32 caracteres por línea y una de 80 mm entran 48. Una frase más larga
que eso no se ve mal, se **corta** — así que se comprueba al guardar, que es
cuando alguien puede arreglarla, y no en medio del servicio.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import ahora_peru_naive

# Los dos anchos de rollo que existen en un local peruano. No es una lista
# corta por pereza: son los dos formatos que fabrican las ticketeras.
ANCHOS = (58, 80)

# Cuántos caracteres entran por línea en cada ancho, con la fuente
# monoespaciada de una térmica normal.
COLUMNAS_POR_ANCHO = {58: 32, 80: 48}

MAXIMO_LINEAS_CABECERA = 4
MAXIMO_LINEAS_PIE = 6

# El logo va impreso en una térmica: una tinta, sin medios tonos y unos
# pocos centímetros de ancho. Más de 64 KB significa que subieron una foto,
# no un logo, y el ticket tardaría en salir.
MAXIMO_LOGO_BYTES = 64 * 1024
FORMATOS_LOGO = ("image/png", "image/jpeg", "image/gif", "image/webp")

_LOGO = re.compile(r"^data:(image/[a-z+]+);base64,(.+)$", re.IGNORECASE | re.DOTALL)

# Caracteres que una ticketera térmica no sabe imprimir y que salen como
# basura. Se avisa al guardar en vez de dejar que aparezcan en el papel.
_NO_IMPRIMIBLE = re.compile(r"[\x00-\x1f\x7f]")


class ErrorDePlantilla(Exception):
    """La personalización no se puede guardar tal como vino."""


@dataclass(frozen=True)
class Plantilla:
    """Lo que el negocio pone de su parte en el papel.

    Todos los campos tienen un valor por defecto útil: un negocio recién dado
    de alta imprime un ticket correcto sin que nadie configure nada.
    """

    ancho_mm: int = 80
    logo: str | None = None
    # Debajo del nombre del negocio: teléfono, sucursal, lo que sea suyo.
    cabecera: list[str] = field(default_factory=list)
    # Al final, después del QR: la despedida y los avisos del local.
    pie: list[str] = field(default_factory=lambda: ["Gracias por su compra"])

    @property
    def columnas(self) -> int:
        return COLUMNAS_POR_ANCHO[self.ancho_mm]

    def como_dict(self) -> dict:
        return asdict(self) | {"columnas": self.columnas}


class PlantillaTicket(Base):
    """La plantilla guardada de un negocio. Una por negocio, o ninguna."""

    __tablename__ = "plantillas_ticket"

    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), primary_key=True)
    ancho_mm: Mapped[int] = mapped_column(Integer, default=80)
    logo: Mapped[str | None] = mapped_column(Text, default=None)
    cabecera_json: Mapped[str] = mapped_column(Text, default="[]")
    pie_json: Mapped[str] = mapped_column(Text, default="[]")
    actualizado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    actualizado_por: Mapped[str | None] = mapped_column(String(120), default=None)

    def como_plantilla(self) -> Plantilla:
        return Plantilla(
            ancho_mm=self.ancho_mm,
            logo=self.logo,
            cabecera=json.loads(self.cabecera_json),
            pie=json.loads(self.pie_json),
        )


def plantilla_de(sesion: Session, negocio: Negocio) -> Plantilla:
    """La plantilla del negocio, o la de fábrica si nunca configuró ninguna.

    Nunca devuelve nada: un negocio sin plantilla imprime igual, con el
    ticket por defecto. Que la personalización sea opcional es lo que evita
    que dar de alta un local tenga un paso más antes de poder cobrar.
    """
    fila = sesion.get(PlantillaTicket, negocio.id)
    return fila.como_plantilla() if fila is not None else Plantilla()


def guardar(
    sesion: Session, negocio: Negocio, propuesta: Plantilla, por: str | None = None
) -> Plantilla:
    """Comprueba y guarda. Lo que no quepa en el papel se rechaza acá."""
    limpia = revisar(propuesta)

    fila = sesion.get(PlantillaTicket, negocio.id)
    if fila is None:
        fila = PlantillaTicket(negocio_id=negocio.id)
        sesion.add(fila)
    fila.ancho_mm = limpia.ancho_mm
    fila.logo = limpia.logo
    fila.cabecera_json = json.dumps(limpia.cabecera, ensure_ascii=False)
    fila.pie_json = json.dumps(limpia.pie, ensure_ascii=False)
    fila.actualizado_en = ahora_peru_naive()
    fila.actualizado_por = (por or "").strip()[:120] or None
    sesion.commit()
    return limpia


def restaurar(sesion: Session, negocio: Negocio) -> Plantilla:
    """Vuelve al ticket de fábrica."""
    fila = sesion.get(PlantillaTicket, negocio.id)
    if fila is not None:
        sesion.delete(fila)
        sesion.commit()
    return Plantilla()


def revisar(propuesta: Plantilla) -> Plantilla:
    """Devuelve la plantilla lista para guardar, o dice qué está mal.

    Se comprueba acá y no al imprimir porque este es el momento en que hay
    una persona mirando la pantalla que puede corregirlo. Descubrir que la
    despedida se corta a la mitad con el local lleno no le sirve a nadie.
    """
    if propuesta.ancho_mm not in ANCHOS:
        raise ErrorDePlantilla(
            f"El papel es de 58 o de 80 mm; {propuesta.ancho_mm} no es un ancho de rollo."
        )

    columnas = COLUMNAS_POR_ANCHO[propuesta.ancho_mm]
    cabecera = _revisar_lineas(propuesta.cabecera, columnas, MAXIMO_LINEAS_CABECERA, "la cabecera")
    pie = _revisar_lineas(propuesta.pie, columnas, MAXIMO_LINEAS_PIE, "el pie")

    return Plantilla(
        ancho_mm=propuesta.ancho_mm,
        logo=_revisar_logo(propuesta.logo),
        cabecera=cabecera,
        pie=pie,
    )


def _revisar_lineas(lineas: list[str], columnas: int, tope: int, donde: str) -> list[str]:
    limpias: list[str] = []
    for cruda in lineas or []:
        texto = _NO_IMPRIMIBLE.sub("", str(cruda)).strip()
        if not texto:
            # Una línea vacía en el formulario es alguien que borró un
            # renglón, no alguien que quiere un espacio en blanco.
            continue
        if len(texto) > columnas:
            raise ErrorDePlantilla(
                f"«{texto}» tiene {len(texto)} caracteres y en un papel de {columnas} "
                f"columnas se cortaría. Acórtala a {columnas} o menos, o pásate a 80 mm."
            )
        limpias.append(texto)

    if len(limpias) > tope:
        raise ErrorDePlantilla(
            f"Son {len(limpias)} líneas en {donde} y el tope es {tope}: "
            "un ticket de medio metro no lo lee nadie."
        )
    return limpias


def _revisar_logo(logo: str | None) -> str | None:
    if not logo:
        return None
    encontrado = _LOGO.match(logo.strip())
    if encontrado is None:
        raise ErrorDePlantilla(
            "El logo tiene que ser una imagen. Súbela desde el botón, no pegues una dirección."
        )
    formato, datos = encontrado.group(1).lower(), encontrado.group(2)
    if formato not in FORMATOS_LOGO:
        raise ErrorDePlantilla(f"El formato {formato} no se puede imprimir. Usa PNG o JPG.")
    try:
        crudo = base64.b64decode(datos, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ErrorDePlantilla("La imagen llegó dañada. Vuelve a subirla.") from error
    if len(crudo) > MAXIMO_LOGO_BYTES:
        raise ErrorDePlantilla(
            f"El logo pesa {len(crudo) // 1024} KB. Una ticketera imprime en una sola "
            f"tinta y unos pocos centímetros: con {MAXIMO_LOGO_BYTES // 1024} KB sobra, "
            "y por encima el ticket tarda en salir."
        )
    return f"data:{formato};base64,{datos}"


def de_varios(sesion: Session, negocios: list[Negocio]) -> dict[int, Plantilla]:
    """Las plantillas de una lista de negocios, en una sola consulta."""
    if not negocios:
        return {}
    filas = sesion.scalars(
        select(PlantillaTicket).where(PlantillaTicket.negocio_id.in_([n.id for n in negocios]))
    ).all()
    return {fila.negocio_id: fila.como_plantilla() for fila in filas}


__all__ = [
    "ANCHOS",
    "COLUMNAS_POR_ANCHO",
    "ErrorDePlantilla",
    "Plantilla",
    "PlantillaTicket",
    "de_varios",
    "plantilla_de",
    "restaurar",
    "revisar",
]
