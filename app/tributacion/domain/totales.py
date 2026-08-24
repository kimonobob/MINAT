from decimal import Decimal

from pydantic import BaseModel

from app.tributacion.domain.money import CERO


class ComprobanteTotales(BaseModel):
    """Totales del comprobante.

    Son generados exclusivamente por TaxCalculator; nunca se aceptan
    totales enviados desde el frontend.

    Nomenclatura alineada con los montos que SUNAT exige a nivel de
    documento en UBL 2.1:

    - total_valor_venta  -> cbc:LineExtensionAmount (total valor de venta)
    - total_precio_venta -> cbc:TaxInclusiveAmount  (total precio de venta)
    - importe_total      -> cbc:PayableAmount       (importe total de la venta)
    """

    total_gravado: Decimal = CERO
    total_exonerado: Decimal = CERO
    total_inafecto: Decimal = CERO
    total_exportacion: Decimal = CERO

    # Reservado: las operaciones gratuitas (catálogo 07, códigos 11-17, 21, 31...)
    # se implementarán en un hito posterior. Hoy el motor no genera ítems
    # gratuitos, por lo que este total permanece en cero de forma explícita.
    total_gratuito: Decimal = CERO

    # Descuento tal como lo aplica la caja, sobre el precio final con IGV.
    total_descuentos: Decimal = CERO
    # Misma rebaja expresada sobre el valor de venta; es la que viaja al XML
    # (cac:AllowanceCharge / cbc:AllowanceTotalAmount).
    total_descuentos_valor_venta: Decimal = CERO

    total_igv: Decimal = CERO
    total_valor_venta: Decimal = CERO
    total_precio_venta: Decimal = CERO
    importe_total: Decimal = CERO
