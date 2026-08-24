"""Registro de lo que cada negocio emitió.

Sin esto MINAT emite y olvida: el CDR queda en disco y no hay nada que
consultar. Esta tabla es la que responde "¿emitieron todo hoy?", "¿qué
rechazó SUNAT?" y "el cliente dice que no le llegó su boleta".

Es además el **registro de ventas** del negocio: cada fila es un comprobante
aceptado con su constancia. Ese es el puente natural hacia el servicio
contable.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.comprobante import ComprobanteCalculado
from app.tributacion.domain.tiempo import ahora_peru
from app.tributacion.sunat.cdr import ConstanciaRecepcion, EstadoComprobante

IMPORTE = Numeric(14, 2)


class ComprobanteEmitido(Base):
    """Un comprobante que MINAT emitió, con lo que respondió SUNAT.

    La restricción de unicidad sobre (negocio, tipo, serie, número) es la
    última red bajo el correlativo: aunque un error en otra capa intentara
    repetir un número, la base no lo permite.
    """

    __tablename__ = "comprobantes"
    __table_args__ = (
        UniqueConstraint(
            "negocio_id", "tipo", "serie", "numero", name="uq_comprobante_por_negocio"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)

    tipo: Mapped[str] = mapped_column(String(2), index=True)
    serie: Mapped[str] = mapped_column(String(4))
    numero: Mapped[int] = mapped_column(Integer)

    fecha_emision: Mapped[date] = mapped_column(Date, index=True)
    emitido_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru)

    cliente_tipo_documento: Mapped[str] = mapped_column(String(1))
    cliente_numero_documento: Mapped[str] = mapped_column(String(20))
    cliente_nombre: Mapped[str] = mapped_column(String(1500))

    moneda: Mapped[str] = mapped_column(String(3), default="PEN")
    total_gravado: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_exonerado: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_inafecto: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_exportacion: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_gratuito: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_igv: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    importe_total: Mapped[Decimal] = mapped_column(IMPORTE, default=0)

    estado: Mapped[str] = mapped_column(String(30), index=True)
    codigo_sunat: Mapped[str | None] = mapped_column(String(10), default=None)
    descripcion_sunat: Mapped[str | None] = mapped_column(String(500), default=None)
    observaciones_json: Mapped[str] = mapped_column(Text, default="[]")
    cdr_archivo: Mapped[str | None] = mapped_column(String(300), default=None)

    # Para boletas: en qué resumen diario se informó. Vacío significa que
    # todavía no se informó, y eso es lo que dispara la alerta más grave.
    resumen_diario: Mapped[str | None] = mapped_column(String(20), default=None)

    negocio: Mapped[Negocio] = relationship()

    @property
    def numeracion(self) -> str:
        return f"{self.serie}-{self.numero:08d}"

    @property
    def observaciones(self) -> list[dict]:
        return json.loads(self.observaciones_json or "[]")

    @property
    def aceptado(self) -> bool:
        return self.estado != EstadoComprobante.RECHAZADO.value

    def como_dict(self) -> dict:
        """Forma en que lo consume el panel."""
        return {
            "comprobante": self.numeracion,
            "tipo": self.tipo,
            "fecha_emision": self.fecha_emision.isoformat(),
            "emitido_en": self.emitido_en.isoformat(),
            "cliente": {
                "tipo_documento": self.cliente_tipo_documento,
                "numero_documento": self.cliente_numero_documento,
                "nombre": self.cliente_nombre,
            },
            "moneda": self.moneda,
            "totales": {
                "gravado": f"{self.total_gravado:.2f}",
                "exonerado": f"{self.total_exonerado:.2f}",
                "inafecto": f"{self.total_inafecto:.2f}",
                "exportacion": f"{self.total_exportacion:.2f}",
                "gratuito": f"{self.total_gratuito:.2f}",
                "igv": f"{self.total_igv:.2f}",
                "importe_total": f"{self.importe_total:.2f}",
            },
            "estado": self.estado,
            "aceptado": self.aceptado,
            "codigo_sunat": self.codigo_sunat,
            "descripcion_sunat": self.descripcion_sunat,
            "observaciones": self.observaciones,
            "resumen_diario": self.resumen_diario,
        }


def registrar(
    negocio: Negocio,
    calculado: ComprobanteCalculado,
    constancia: ConstanciaRecepcion | None,
    cdr_archivo: str | None = None,
) -> ComprobanteEmitido:
    """Arma la fila a partir de lo emitido y lo que respondió SUNAT.

    `constancia` en None significa que el envío no llegó a completarse
    (SUNAT caída, corte de red). El comprobante queda como *pendiente*: se
    emitió y consumió su número, pero todavía no está informado.
    """
    comprobante = calculado.comprobante
    totales = calculado.totales
    estado = constancia.estado if constancia is not None else EstadoComprobante.PENDIENTE
    return ComprobanteEmitido(
        negocio_id=negocio.id,
        tipo=comprobante.tipo.value,
        serie=comprobante.serie,
        numero=comprobante.numero,
        fecha_emision=comprobante.fecha_emision,
        cliente_tipo_documento=comprobante.cliente.tipo_documento.value,
        cliente_numero_documento=comprobante.cliente.numero_documento,
        cliente_nombre=comprobante.cliente.nombre_razon_social,
        moneda=comprobante.moneda.value,
        total_gravado=totales.total_gravado,
        total_exonerado=totales.total_exonerado,
        total_inafecto=totales.total_inafecto,
        total_exportacion=totales.total_exportacion,
        total_gratuito=totales.total_gratuito,
        total_igv=totales.total_igv,
        importe_total=totales.importe_total,
        estado=estado.value,
        codigo_sunat=constancia.codigo if constancia else None,
        descripcion_sunat=constancia.descripcion if constancia else None,
        observaciones_json=json.dumps(
            [
                {"codigo": o.codigo, "descripcion": o.descripcion}
                for o in (constancia.observaciones if constancia else [])
            ],
            ensure_ascii=False,
        ),
        cdr_archivo=cdr_archivo,
    )


__all__ = ["ComprobanteEmitido", "registrar"]
