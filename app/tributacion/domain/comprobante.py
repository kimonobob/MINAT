from datetime import date, time

from pydantic import BaseModel, Field, model_validator

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.documentos import (
    validar_cliente_para_comprobante,
    validar_serie_comprobante,
)
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.enums import Moneda, TipoComprobante, TipoOperacion
from app.tributacion.domain.item import ComprobanteItem, ItemCalculado
from app.tributacion.domain.tiempo import fecha_emision_peru, hora_emision_peru
from app.tributacion.domain.totales import ComprobanteTotales

CORRELATIVO_MAXIMO = 99_999_999


class Comprobante(BaseModel):
    """Comprobante interno previo a la emisión.

    El campo totales es opcional y solo informativo: el valor real lo
    calcula el motor (TaxCalculator) y nunca se confía en valores externos.
    """

    tipo: TipoComprobante
    serie: str
    # SUNAT admite un correlativo de hasta 8 dígitos por serie.
    numero: int = Field(ge=1, le=CORRELATIVO_MAXIMO)
    # Siempre en hora peruana: el reloj del servidor puede estar en UTC.
    fecha_emision: date = Field(default_factory=fecha_emision_peru)
    hora_emision: time = Field(default_factory=hora_emision_peru)
    moneda: Moneda = Moneda.PEN
    # cbc:ProfileID en el XML UBL 2.1 (catálogo 51).
    tipo_operacion: TipoOperacion = TipoOperacion.VENTA_INTERNA
    emisor: EmpresaEmisora
    establecimiento: Establecimiento
    cliente: Cliente
    items: list[ComprobanteItem] = Field(min_length=1)
    observaciones: str | None = None
    totales: ComprobanteTotales | None = None

    @model_validator(mode="after")
    def _validar_documento(self) -> "Comprobante":
        self.serie = validar_serie_comprobante(self.tipo, self.serie)
        validar_cliente_para_comprobante(self.tipo, self.cliente.tipo_documento)
        return self


class ComprobanteCalculado(BaseModel):
    """Resultado del motor tributario: comprobante + ítems + totales calculados."""

    comprobante: Comprobante
    items: list[ItemCalculado]
    totales: ComprobanteTotales
