"""Comprobar que lo emitido sigue intacto en el disco.

El XML firmado ES el comprobante, y hay obligación de conservarlo tal cual.
"Tal cual" se puede comprobar: la firma cubre cada byte del contenido, así
que un XML tocado después de firmarse ya no verifica. Y el registro guarda
el valor resumen (DigestValue) de lo que se envió, así que un archivo
reemplazado por otro comprobante, aunque esté bien firmado, tampoco pasa.

    python -m scripts.verificar_integridad

Lo que encuentra, de más grave a menos:

- `xml_faltante`: el registro apunta a un XML que no está. No hay qué
  entregarle al cliente ni qué reenviar.
- `xml_alterado`: el contenido ya no coincide con su propia firma.
- `xml_reemplazado`: la firma es válida, pero es la de OTRO documento: el
  valor resumen no es el que quedó registrado al emitir.
- `correlativo_atrasado`: una serie va en un número menor que el último
  comprobante que existe. El próximo repetiría un número, y eso es lo único
  que SUNAT no perdona. Pasa al restaurar una base más vieja que los
  archivos, o cuando otro proceso dejó un XML en la carpeta.
- `cdr_faltante`: un comprobante aceptado sin su constancia en el disco.
- `xml_sin_registro`: un XML firmado que la base no conoce: se emitió
  después de la foto que se restauró, o lo dejó otro proceso.
- `negocio_sin_registro`: hay XML de un RUC que la base no tiene.
- `sin_xml`: un registro que nunca guardó su XML (anteriores al registro).

No arregla nada: avisa. Lo que haya que hacer (restaurar de un respaldo,
pedir el CDR a SUNAT) lo decide una persona.

Las rutas del registro son relativas a la carpeta de datos de la
instalación. `raiz` dice cuál es; sin ella, la carpeta actual.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio, Serie
from app.tributacion.almacen import carpeta
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.firma import ErrorDeFirma, verificar_firma
from app.tributacion.sunat.representacion import ErrorDeRepresentacion, resumen_de_firma

CRITICA, ALTA = "critica", "alta"

_ACEPTADOS = {
    EstadoComprobante.ACEPTADO.value,
    EstadoComprobante.ACEPTADO_CON_OBSERVACIONES.value,
}

# RUC-TIPO-SERIE-NUMERO.xml, como los nombra la emisión. Los resúmenes
# (RC-...) no entran: no gastan numeración de comprobantes.
_NOMBRE_DE_COMPROBANTE = re.compile(
    r"^(?P<ruc>\d{11})-(?P<tipo>\d{2})-(?P<serie>[A-Z0-9]{4})-(?P<numero>\d{1,8})\.xml$"
)


@dataclass(frozen=True)
class Hallazgo:
    tipo: str
    severidad: str
    ruc: str
    comprobante: str
    detalle: str

    def como_dict(self) -> dict:
        return {
            "tipo": self.tipo,
            "severidad": self.severidad,
            "ruc": self.ruc,
            "comprobante": self.comprobante,
            "detalle": self.detalle,
        }


def revisar(
    sesion: Session, negocio: Negocio | None = None, *, raiz: Path | None = None
) -> list[Hallazgo]:
    """Revisa los comprobantes de un negocio, o de todos, y devuelve lo que falla."""
    consulta = select(ComprobanteEmitido, Negocio).join(
        Negocio, Negocio.id == ComprobanteEmitido.negocio_id
    )
    if negocio is not None:
        consulta = consulta.where(ComprobanteEmitido.negocio_id == negocio.id)

    hallazgos: list[Hallazgo] = []
    for fila, dueno in sesion.execute(consulta.order_by(ComprobanteEmitido.id)):
        hallazgos += _revisar_uno(fila, dueno.ruc, raiz)

    negocios = [negocio] if negocio is not None else list(sesion.scalars(select(Negocio)))
    for dueno in negocios:
        hallazgos += _sin_registro(sesion, dueno, raiz)
        hallazgos += _correlativos(sesion, dueno, raiz)
    if negocio is None:
        hallazgos += _negocios_sin_registro({dueno.ruc for dueno in negocios}, raiz)

    orden = {CRITICA: 0, ALTA: 1}
    return sorted(hallazgos, key=lambda h: orden[h.severidad])


def en_la_instalacion(ruta: str | Path, raiz: Path | None) -> Path:
    """Una ruta del registro, resuelta dentro de la carpeta de la instalación."""
    camino = Path(ruta)
    if raiz is None or camino.is_absolute():
        return camino
    return raiz / camino


def comprobante_del_archivo(nombre: str) -> tuple[str, str, str, int] | None:
    """(RUC, tipo, serie, número) de un XML de comprobante; None si no es uno."""
    partes = _NOMBRE_DE_COMPROBANTE.match(nombre)
    if not partes:
        return None
    return partes["ruc"], partes["tipo"], partes["serie"], int(partes["numero"])


def xml_en_disco(ruc: str, raiz: Path | None = None) -> dict[tuple[str, str, int], Path]:
    """Los XML de comprobantes de un RUC que hay en el disco, por (tipo, serie, número)."""
    origen = en_la_instalacion(carpeta("xml"), raiz) / ruc
    if not origen.is_dir():
        return {}
    encontrados = {}
    for archivo in origen.iterdir():
        partes = comprobante_del_archivo(archivo.name)
        if partes and partes[0] == ruc and archivo.is_file():
            encontrados[partes[1:]] = archivo
    return encontrados


def ultimos_numeros(
    sesion: Session, negocio: Negocio, raiz: Path | None = None
) -> dict[tuple[str, str], int]:
    """El número más alto que existe en cada serie, sumando la base y el disco."""
    registrados = sesion.execute(
        select(
            ComprobanteEmitido.tipo,
            ComprobanteEmitido.serie,
            func.max(ComprobanteEmitido.numero),
        )
        .where(ComprobanteEmitido.negocio_id == negocio.id)
        .group_by(ComprobanteEmitido.tipo, ComprobanteEmitido.serie)
    )
    maximos = {(tipo, serie): numero for tipo, serie, numero in registrados}
    for tipo, serie, numero in xml_en_disco(negocio.ruc, raiz):
        maximos[(tipo, serie)] = max(maximos.get((tipo, serie), 0), numero)
    return maximos


def _sin_registro(sesion: Session, negocio: Negocio, raiz: Path | None) -> list[Hallazgo]:
    conocidos = set(
        sesion.execute(
            select(
                ComprobanteEmitido.tipo, ComprobanteEmitido.serie, ComprobanteEmitido.numero
            ).where(ComprobanteEmitido.negocio_id == negocio.id)
        ).tuples()
    )
    constancias = en_la_instalacion(carpeta("cdr"), raiz) / negocio.ruc
    encontrados = []
    for (tipo, serie, numero), archivo in sorted(xml_en_disco(negocio.ruc, raiz).items()):
        if (tipo, serie, numero) in conocidos:
            continue
        if (constancias / f"R-{archivo.stem}.zip").is_file():
            detalle = (
                f"{archivo.name} está firmado y tiene constancia, pero la base no lo registra. "
                "Si es de una prueba, apartarlo; si es una venta, registrarlo."
            )
        else:
            detalle = (
                f"{archivo.name} está firmado, pero la base no lo registra y no tiene "
                "constancia: consultar en SUNAT si llegó. Si es de una prueba, apartarlo."
            )
        # Con el tipo delante: sin registro no hay fila que diga si B001-1 es
        # la boleta o la nota de crédito, que comparten serie.
        encontrados.append(
            Hallazgo("xml_sin_registro", ALTA, negocio.ruc, f"{tipo}-{serie}-{numero:08d}", detalle)
        )
    return encontrados


def _correlativos(sesion: Session, negocio: Negocio, raiz: Path | None) -> list[Hallazgo]:
    vamos_en = {
        (fila.tipo, fila.serie): fila.ultimo_numero
        for fila in sesion.scalars(select(Serie).where(Serie.negocio_id == negocio.id))
    }
    encontrados = []
    for (tipo, serie), maximo in sorted(ultimos_numeros(sesion, negocio, raiz).items()):
        actual = vamos_en.get((tipo, serie), 0)
        if maximo > actual:
            encontrados.append(
                Hallazgo(
                    "correlativo_atrasado",
                    CRITICA,
                    negocio.ruc,
                    serie,
                    f"La serie {serie} (tipo {tipo}) va en {actual}, pero ya existe el "
                    f"{maximo}: el próximo comprobante repetiría un número. Al restaurar, "
                    "scripts.restaurar la adelanta sola.",
                )
            )
    return encontrados


def _negocios_sin_registro(rucs: set[str], raiz: Path | None) -> list[Hallazgo]:
    origen = en_la_instalacion(carpeta("xml"), raiz)
    if not origen.is_dir():
        return []
    return [
        Hallazgo(
            "negocio_sin_registro",
            ALTA,
            hijo.name,
            "",
            "Hay XML firmados de este RUC pero la base no tiene el negocio. Si se vuelve a "
            "dar de alta, fijar cada serie desde el último número que hay en el disco.",
        )
        for hijo in sorted(origen.iterdir())
        if hijo.is_dir() and hijo.name not in rucs and xml_en_disco(hijo.name, raiz)
    ]


def _revisar_uno(fila: ComprobanteEmitido, ruc: str, raiz: Path | None) -> list[Hallazgo]:
    def hallazgo(tipo: str, severidad: str, detalle: str) -> Hallazgo:
        return Hallazgo(tipo, severidad, ruc, fila.numeracion, detalle)

    encontrados = []
    if not fila.xml_archivo:
        encontrados.append(hallazgo("sin_xml", ALTA, "El registro nunca guardó su XML firmado."))
    else:
        ruta = en_la_instalacion(fila.xml_archivo, raiz)
        if not ruta.is_file():
            encontrados.append(
                hallazgo("xml_faltante", CRITICA, f"No está {ruta.name}: restaurarlo del respaldo.")
            )
        else:
            encontrados += _revisar_xml(ruta.read_bytes(), fila, hallazgo)

    constancia = en_la_instalacion(fila.cdr_archivo, raiz) if fila.cdr_archivo else None
    if fila.estado in _ACEPTADOS and not (constancia and constancia.is_file()):
        encontrados.append(
            hallazgo(
                "cdr_faltante",
                ALTA,
                "Aceptado, pero su constancia no está en el disco: se puede volver a "
                "pedir a SUNAT con la consulta de CDR.",
            )
        )
    return encontrados


def _revisar_xml(crudo: bytes, fila: ComprobanteEmitido, hallazgo) -> list[Hallazgo]:
    try:
        intacto = verificar_firma(crudo)
    except (ErrorDeFirma, ValueError, SyntaxError) as error:
        return [hallazgo("xml_alterado", CRITICA, f"El XML ya no se puede verificar: {error}")]
    if not intacto:
        return [
            hallazgo(
                "xml_alterado",
                CRITICA,
                "El contenido no coincide con su firma: se modificó después de firmarse.",
            )
        ]
    try:
        resumen = resumen_de_firma(crudo)
    except ErrorDeRepresentacion as error:
        return [hallazgo("xml_alterado", CRITICA, str(error))]
    if fila.hash_firma and resumen != fila.hash_firma:
        return [
            hallazgo(
                "xml_reemplazado",
                CRITICA,
                "Está bien firmado, pero no es el documento que se registró al emitir.",
            )
        ]
    return []


__all__ = [
    "ALTA",
    "CRITICA",
    "Hallazgo",
    "comprobante_del_archivo",
    "en_la_instalacion",
    "revisar",
    "ultimos_numeros",
    "xml_en_disco",
]
