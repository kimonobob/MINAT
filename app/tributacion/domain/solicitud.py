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
from app.tributacion.domain.comprobante import MAXIMO_ITEMS
from app.tributacion.domain.enums import (
    FormaPago,
    Moneda,
    TipoComprobante,
    TipoNotaCredito,
    TipoOperacion,
)
from app.tributacion.domain.item import ComprobanteItem
from app.tributacion.domain.money import ImporteDecimal
from app.tributacion.domain.nota import DocumentoAfectado


class SolicitudComprobante(BaseModel):
    """Petición de emisión."""

    model_config = ConfigDict(extra="forbid")

    tipo: TipoComprobante
    serie: str
    moneda: Moneda = Moneda.PEN

    # El tipo de cambio solo hace falta si se cobra en otra moneda, y aun
    # así casi nunca se manda: MINAT consulta el del día y lo guarda. Está
    # acá para el caso en que el servicio no responda y el local no pueda
    # quedarse sin facturar — y para quien ya tiene el dato en su sistema.
    tipo_cambio: ImporteDecimal | None = Field(default=None, gt=0)
    tipo_operacion: TipoOperacion = TipoOperacion.VENTA_INTERNA
    forma_pago: FormaPago = FormaPago.CONTADO
    cliente: Cliente
    items: list[ComprobanteItem] = Field(min_length=1, max_length=MAXIMO_ITEMS)
    observaciones: str | None = Field(default=None, max_length=500)

    # Cómo llama el emisor a esta venta en su propio sistema. Opcional, pero
    # es lo que hace que reintentar sea seguro: dos envíos con la misma
    # referencia devuelven el mismo comprobante en vez de emitir dos.
    referencia_externa: str | None = Field(default=None, max_length=60)


class SolicitudNotaCredito(BaseModel):
    """Petición para corregir o anular un comprobante ya emitido.

    Los ítems son opcionales, y esa es la diferencia entre los dos casos
    que aparecen en un local:

    - **Anular la venta entera** (lo habitual): no se mandan ítems y MINAT
      copia los del comprobante original. Así la nota anula exactamente lo
      que se emitió, sin que la caja tenga que reconstruirlo ni pueda
      equivocarse en un céntimo.
    - **Devolver una parte**: se mandan solo los ítems que se devuelven.
    """

    model_config = ConfigDict(extra="forbid")

    serie: str
    tipo_nota: TipoNotaCredito = TipoNotaCredito.ANULACION_OPERACION
    motivo: str = Field(min_length=3, max_length=250)
    afectado: DocumentoAfectado
    items: list[ComprobanteItem] | None = Field(default=None, max_length=MAXIMO_ITEMS)
    referencia_externa: str | None = Field(default=None, max_length=60)


__all__ = ["SolicitudComprobante", "SolicitudNotaCredito"]
