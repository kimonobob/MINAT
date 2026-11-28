from decimal import Decimal

from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.domain.documentos import validar_identificacion_por_importe
from app.tributacion.domain.enums import TipoAfectacionIGV
from app.tributacion.domain.item import ComprobanteItem, ItemCalculado
from app.tributacion.domain.money import (
    CERO,
    UNO,
    factor_desde_porcentaje,
    money,
    unitario,
)
from app.tributacion.domain.totales import ComprobanteTotales
from app.tributacion.services.document_validator import DocumentValidator

_ACUMULADOR_POR_AFECTACION = {
    TipoAfectacionIGV.GRAVADO: "total_gravado",
    TipoAfectacionIGV.EXONERADO: "total_exonerado",
    TipoAfectacionIGV.INAFECTO: "total_inafecto",
    TipoAfectacionIGV.EXPORTACION: "total_exportacion",
}


class TaxCalculator:
    """Motor de cálculo tributario interno de MINAT.

    Fuente única de las fórmulas: los precios unitarios se interpretan como
    precio final con impuestos y se derivan base e IGV únicamente aquí.

    La implementación tributaria completa de exportaciones (regímenes,
    moneda obligatoria, etc.) se realizará posteriormente; por ahora la
    afectación 40 se reconoce y acumula sin generar IGV.
    """

    def __init__(self, validador: DocumentValidator | None = None) -> None:
        self._validador = validador or DocumentValidator()

    def calcular(self, comprobante: Comprobante) -> ComprobanteCalculado:
        self._validador.validar(comprobante)
        items_calculados = [self._calcular_item(item) for item in comprobante.items]
        totales = self._acumular_totales(items_calculados)
        validar_identificacion_por_importe(
            comprobante.tipo,
            comprobante.cliente.tipo_documento,
            totales.importe_total,
            comprobante.moneda.value,
        )
        return ComprobanteCalculado(
            comprobante=comprobante, items=items_calculados, totales=totales
        )

    def _calcular_item(self, item: ComprobanteItem) -> ItemCalculado:
        importe_bruto = item.importe_bruto
        importe_final = money(importe_bruto - item.descuento)
        descuento = money(item.descuento)

        if item.afectacion_igv == TipoAfectacionIGV.GRAVADO:
            divisor = UNO + factor_desde_porcentaje(item.tasa_igv)
            valor_venta = money(importe_final / divisor)
            igv = money(importe_final - valor_venta)
            valor_unitario = unitario(item.precio_unitario / divisor)
            descuento_valor_venta = money(item.descuento / divisor)
            descuento_igv = descuento - descuento_valor_venta
        else:
            valor_venta = importe_final
            igv = CERO
            valor_unitario = unitario(item.precio_unitario)
            descuento_valor_venta = descuento
            descuento_igv = CERO

        return ItemCalculado(
            codigo=item.codigo,
            descripcion=item.descripcion,
            unidad_medida=item.unidad_medida,
            codigo_sunat=item.codigo_sunat,
            cantidad=item.cantidad,
            precio_unitario=item.precio_unitario,
            precio_venta_unitario=unitario((valor_venta + igv) / item.cantidad),
            valor_unitario=valor_unitario,
            afectacion_igv=item.afectacion_igv,
            tasa_igv=item.tasa_igv,
            importe_bruto=money(importe_bruto),
            descuento=descuento,
            descuento_valor_venta=descuento_valor_venta,
            descuento_igv=descuento_igv,
            importe_final=importe_final,
            valor_venta=valor_venta,
            igv=igv,
        )

    def _acumular_totales(self, items: list[ItemCalculado]) -> ComprobanteTotales:
        acumulados: dict[str, Decimal] = {
            campo: Decimal("0") for campo in _ACUMULADOR_POR_AFECTACION.values()
        }
        total_descuentos = Decimal("0")
        total_descuentos_valor_venta = Decimal("0")
        total_igv = Decimal("0")

        for item in items:
            acumulados[_ACUMULADOR_POR_AFECTACION[item.afectacion_igv]] += item.valor_venta
            total_igv += item.igv
            total_descuentos += item.descuento
            total_descuentos_valor_venta += item.descuento_valor_venta

        total_valor_venta = sum(acumulados.values(), Decimal("0"))
        total_precio_venta = total_valor_venta + total_igv

        return ComprobanteTotales(
            **{campo: money(valor) for campo, valor in acumulados.items()},
            total_gratuito=CERO,
            total_descuentos=money(total_descuentos),
            total_descuentos_valor_venta=money(total_descuentos_valor_venta),
            total_igv=money(total_igv),
            total_valor_venta=money(total_valor_venta),
            total_precio_venta=money(total_precio_venta),
            importe_total=money(total_precio_venta),
        )
