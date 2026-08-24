"""Lo que un negocio pide emitir.

Distinto del `Comprobante`, y a propósito. El comprobante es el documento ya
formado: tiene emisor, correlativo y fecha. La solicitud es lo que llega por
la API, y **no puede traer ninguna de esas tres cosas**:

- El **emisor** sale del negocio autenticado. Si viniera en la petición,
  cualquiera podría emitir a nombre de cualquier RUC.
- El **correlativo** lo reserva MINAT contra la base. Si lo eligiera el
  cliente, dos cajas emitirían el mismo número.
- El **establecimiento** sale también del negocio.

La caja manda lo que sabe: qué se vendió y a quién.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.enums import (
    FormaPago,
    Moneda,
    TipoComprobante,
    TipoOperacion,
)
from app.tributacion.domain.item import ComprobanteItem


class SolicitudComprobante(BaseModel):
    """Petición de emisión."""

    model_config = ConfigDict(extra="forbid")

    tipo: TipoComprobante
    serie: str
    moneda: Moneda = Moneda.PEN
    tipo_operacion: TipoOperacion = TipoOperacion.VENTA_INTERNA
    forma_pago: FormaPago = FormaPago.CONTADO
    cliente: Cliente
    items: list[ComprobanteItem] = Field(min_length=1)
    observaciones: str | None = Field(default=None, max_length=500)


__all__ = ["SolicitudComprobante"]
