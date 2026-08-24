from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tributacion.domain.enums import TipoAfectacionIGV, UnidadMedida
from app.tributacion.domain.money import CERO, ImporteDecimal


class ComprobanteItem(BaseModel):
    """Ítem de un comprobante.

    precio_unitario representa el PRECIO FINAL CON IMPUESTOS (lo que paga el
    consumidor en el POS); base imponible e IGV se derivan en TaxCalculator.
    La tasa_igv es configurable por ítem (18.00 estándar; el motor no decide
    tasas especiales: es configuración administrativa del contribuyente).
    """

    # Un campo desconocido es casi siempre un error del emisor (nombre mal
    # escrito, dato que se cree aplicado y se ignora). En software de dinero
    # eso debe fallar, no pasar en silencio.
    model_config = ConfigDict(extra="forbid")

    # SUNAT: cbc:ID del ítem es an..30 y cbc:Description an..500
    # (ERROR 2027; la guía de 2017 decía 250, las reglas vigentes 500).
    codigo: str = Field(min_length=1, max_length=30)
    descripcion: str = Field(min_length=1, max_length=500)
    unidad_medida: UnidadMedida
    cantidad: ImporteDecimal = Field(gt=0)
    precio_unitario: ImporteDecimal = Field(gt=0)
    afectacion_igv: TipoAfectacionIGV
    tasa_igv: ImporteDecimal = Field(default=Decimal("18.00"), gt=0, le=100)
    descuento: ImporteDecimal = Field(default=CERO, ge=0)
    # Código de producto SUNAT/UNSPSC (cac:CommodityClassification). Opcional.
    codigo_sunat: str | None = Field(default=None, pattern=r"^\d{8}$")

    @property
    def importe_bruto(self) -> Decimal:
        return self.cantidad * self.precio_unitario

    @model_validator(mode="after")
    def _validar_descuento(self) -> "ComprobanteItem":
        if self.descuento >= self.importe_bruto:
            raise ValueError(
                "El descuento debe ser menor al importe bruto del ítem: un ítem que "
                "queda en cero es una operación gratuita (catálogo 07, códigos 11-17) "
                "y aún no está soportada"
            )
        return self


class ItemCalculado(BaseModel):
    """Resultado tributario detallado de un ítem calculado.

    Base directa para el XML UBL 2.1 que se generará en un hito posterior.
    Convive el par de magnitudes que SUNAT exige por línea:

    - precio_unitario: precio de venta unitario CON impuestos
      (cac:AlternativeConditionPrice).
    - valor_unitario: valor de venta unitario SIN impuestos (cbc:PriceAmount).

    El descuento se recibe sobre el precio final (lo natural en un POS) y se
    desagrega aquí en su parte de valor de venta y su parte de IGV, porque
    SUNAT expresa el descuento (cac:AllowanceCharge) sobre el valor de venta.
    """

    codigo: str
    descripcion: str
    unidad_medida: UnidadMedida
    codigo_sunat: str | None
    cantidad: Decimal
    precio_unitario: Decimal
    # Precio de venta unitario ya rebajado: (valor_venta + igv) / cantidad.
    # Es el que viaja al XML; SUNAT lo recalcula así (ERROR 3270).
    precio_venta_unitario: Decimal
    valor_unitario: Decimal
    afectacion_igv: TipoAfectacionIGV
    tasa_igv: Decimal
    importe_bruto: Decimal
    descuento: Decimal
    descuento_valor_venta: Decimal
    descuento_igv: Decimal
    importe_final: Decimal
    valor_venta: Decimal
    igv: Decimal
