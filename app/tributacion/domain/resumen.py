"""Resumen diario de boletas de venta y notas vinculadas.

Las boletas no se informan una por una: se agrupan en un resumen diario que
se envía el mismo día de emisión o, a más tardar, dentro de los siete días
calendario siguientes (guía del Resumen Diario, sección 1).

Ese resumen se manda con `sendSummary`, que responde un **ticket** en vez de
un CDR. La constancia se recoge después con `getStatus`.

El resumen se expresa siempre en soles (sección 1.1 de la guía).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tributacion.domain.comprobante import ComprobanteCalculado
from app.tributacion.domain.empresa import EmpresaEmisora
from app.tributacion.domain.enums import Moneda, TipoComprobante, TipoDocumentoIdentidad
from app.tributacion.domain.money import CERO, ImporteDecimal
from app.tributacion.domain.tiempo import fecha_emision_peru

CORRELATIVO_MAXIMO_RESUMEN = 99_999


class EstadoResumen(str, Enum):
    """Qué se informa de cada línea (campo 22 de la guía)."""

    ADICIONAR = "1"
    MODIFICAR = "2"
    ANULADO = "3"


class LineaResumen(BaseModel):
    """Una boleta dentro del resumen.

    No lleva ítems: el resumen informa totales por comprobante, no el detalle.
    """

    model_config = ConfigDict(extra="forbid")

    tipo: TipoComprobante = TipoComprobante.BOLETA
    serie: str = Field(min_length=4, max_length=4)
    numero: int = Field(ge=1, le=99_999_999)
    cliente_tipo_documento: TipoDocumentoIdentidad
    cliente_numero_documento: str = Field(min_length=1)
    estado: EstadoResumen = EstadoResumen.ADICIONAR

    importe_total: ImporteDecimal = Field(ge=0)
    total_gravado: ImporteDecimal = Field(default=CERO, ge=0)
    total_exonerado: ImporteDecimal = Field(default=CERO, ge=0)
    total_inafecto: ImporteDecimal = Field(default=CERO, ge=0)
    total_exportacion: ImporteDecimal = Field(default=CERO, ge=0)
    total_gratuito: ImporteDecimal = Field(default=CERO, ge=0)
    total_igv: ImporteDecimal = Field(default=CERO, ge=0)
    # La tasa del IGV con que se emitió la boleta (18.00, o la reducida de un
    # restaurante). SUNAT la exige en cada línea: sin ella rechaza el resumen
    # entero con 2992 "Tasa del tributo faltante para código 1000". Lo
    # encontró la prueba en vivo contra beta del 27 de octubre de 2026.
    tasa_igv: ImporteDecimal = Field(default=Decimal("18.00"), gt=0, le=100)

    @property
    def numeracion(self) -> str:
        """Serie y correlativo tal como van en cbc:ID de la línea."""
        return f"{self.serie}-{self.numero:08d}"

    @classmethod
    def desde_comprobante(
        cls, calculado: ComprobanteCalculado, estado: EstadoResumen = EstadoResumen.ADICIONAR
    ) -> LineaResumen:
        """Arma la línea a partir de un comprobante ya calculado.

        Es el puente natural: la caja ya calculó la boleta para imprimirla;
        el resumen reutiliza esos mismos totales sin recalcular nada.
        """
        comprobante = calculado.comprobante
        if comprobante.moneda is not Moneda.PEN:
            raise ValueError(
                "El resumen diario se expresa en soles; "
                f"la boleta {comprobante.serie}-{comprobante.numero} está en "
                f"{comprobante.moneda.value}"
            )
        totales = calculado.totales
        return cls(
            tipo=comprobante.tipo,
            serie=comprobante.serie,
            numero=comprobante.numero,
            cliente_tipo_documento=comprobante.cliente.tipo_documento,
            cliente_numero_documento=comprobante.cliente.numero_documento,
            estado=estado,
            importe_total=totales.importe_total,
            total_gravado=totales.total_gravado,
            total_exonerado=totales.total_exonerado,
            total_inafecto=totales.total_inafecto,
            total_exportacion=totales.total_exportacion,
            total_gratuito=totales.total_gratuito,
            total_igv=totales.total_igv,
            # Un comprobante lleva una sola tasa (dos tasas no se emiten), así
            # que la de su primer ítem es la de todos.
            tasa_igv=calculado.items[0].tasa_igv if calculado.items else Decimal("18.00"),
        )


class ResumenDiario(BaseModel):
    """Conjunto de boletas emitidas un mismo día."""

    model_config = ConfigDict(extra="forbid")

    emisor: EmpresaEmisora
    # cbc:ReferenceDate: el día en que se emitieron las boletas.
    fecha_emision: date
    # cbc:IssueDate: el día en que se genera el resumen. Debe coincidir con
    # la fecha del nombre del archivo (ERROR 2346).
    fecha_generacion: date = Field(default_factory=fecha_emision_peru)
    correlativo: int = Field(default=1, ge=1, le=CORRELATIVO_MAXIMO_RESUMEN)
    lineas: list[LineaResumen] = Field(min_length=1)

    @model_validator(mode="after")
    def _validar(self) -> ResumenDiario:
        if self.fecha_generacion < self.fecha_emision:
            raise ValueError(
                "El resumen no puede generarse antes del día que informa: "
                f"generación {self.fecha_generacion}, emisión {self.fecha_emision}"
            )
        numeraciones = [linea.numeracion for linea in self.lineas]
        repetidas = {n for n in numeraciones if numeraciones.count(n) > 1}
        if repetidas:
            raise ValueError(f"Hay comprobantes repetidos en el resumen: {sorted(repetidas)}")
        return self

    @property
    def identificador(self) -> str:
        """cbc:ID del resumen, formato [R][C]-[0-9]{8}-[0-9]{1,5}."""
        return f"RC-{self.fecha_generacion:%Y%m%d}-{self.correlativo}"

    @property
    def nombre_archivo(self) -> str:
        """RUC-RC-YYYYMMDD-correlativo.xml, coherente con cbc:ID (ERROR 2220)."""
        return f"{self.emisor.ruc}-{self.identificador}.xml"

    def total(self, campo: str) -> Decimal:
        return sum((getattr(linea, campo) for linea in self.lineas), CERO)


__all__ = [
    "CORRELATIVO_MAXIMO_RESUMEN",
    "EstadoResumen",
    "LineaResumen",
    "ResumenDiario",
]
