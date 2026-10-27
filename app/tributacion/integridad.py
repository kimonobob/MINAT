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
- `cdr_faltante`: un comprobante aceptado sin su constancia en el disco.
- `sin_xml`: un registro que nunca guardó su XML (anteriores al registro).

No arregla nada: avisa. Lo que haya que hacer (restaurar de un respaldo,
pedir el CDR a SUNAT) lo decide una persona.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio
from app.tributacion.sunat.cdr import EstadoComprobante
from app.tributacion.sunat.firma import ErrorDeFirma, verificar_firma
from app.tributacion.sunat.representacion import ErrorDeRepresentacion, resumen_de_firma

CRITICA, ALTA = "critica", "alta"

_ACEPTADOS = {
    EstadoComprobante.ACEPTADO.value,
    EstadoComprobante.ACEPTADO_CON_OBSERVACIONES.value,
}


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


def revisar(sesion: Session, negocio: Negocio | None = None) -> list[Hallazgo]:
    """Revisa los comprobantes de un negocio, o de todos, y devuelve lo que falla."""
    consulta = select(ComprobanteEmitido, Negocio).join(
        Negocio, Negocio.id == ComprobanteEmitido.negocio_id
    )
    if negocio is not None:
        consulta = consulta.where(ComprobanteEmitido.negocio_id == negocio.id)

    hallazgos: list[Hallazgo] = []
    for fila, dueno in sesion.execute(consulta.order_by(ComprobanteEmitido.id)):
        hallazgos += _revisar_uno(fila, dueno.ruc)
    orden = {CRITICA: 0, ALTA: 1}
    return sorted(hallazgos, key=lambda h: orden[h.severidad])


def _revisar_uno(fila: ComprobanteEmitido, ruc: str) -> list[Hallazgo]:
    def hallazgo(tipo: str, severidad: str, detalle: str) -> Hallazgo:
        return Hallazgo(tipo, severidad, ruc, fila.numeracion, detalle)

    encontrados = []
    if not fila.xml_archivo:
        encontrados.append(hallazgo("sin_xml", ALTA, "El registro nunca guardó su XML firmado."))
    else:
        ruta = Path(fila.xml_archivo)
        if not ruta.is_file():
            encontrados.append(
                hallazgo("xml_faltante", CRITICA, f"No está {ruta.name}: restaurarlo del respaldo.")
            )
        else:
            encontrados += _revisar_xml(ruta.read_bytes(), fila, hallazgo)

    if fila.estado in _ACEPTADOS and not (fila.cdr_archivo and Path(fila.cdr_archivo).is_file()):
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


__all__ = ["ALTA", "CRITICA", "Hallazgo", "revisar"]
