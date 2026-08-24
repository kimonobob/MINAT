from decimal import Decimal

from app.tributacion.domain.enums import TipoAfectacionIGV, TipoComprobante
from app.tributacion.services.tax_calculator import TaxCalculator
from tests.conftest import construir_item


def test_1_gravado_precio_118_base_100_igv_18(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="118.00")],
        )
    )
    item = resultado.items[0]
    assert item.valor_venta == Decimal("100.00")
    assert item.igv == Decimal("18.00")
    assert item.importe_final == Decimal("118.00")
    assert resultado.totales.total_gravado == Decimal("100.00")
    assert resultado.totales.total_igv == Decimal("18.00")
    assert resultado.totales.importe_total == Decimal("118.00")


def test_2_gravado_precio_30_base_mas_igv_igual_30(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="30.00")],
        )
    )
    item = resultado.items[0]
    assert item.valor_venta == Decimal("25.42")
    assert item.igv == Decimal("4.58")
    assert item.valor_venta + item.igv == Decimal("30.00")


def test_3_dos_unidades_precio_10_total_20(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(cantidad="2", precio_unitario="10.00")],
        )
    )
    assert resultado.totales.importe_total == Decimal("20.00")
    assert resultado.totales.total_gravado == Decimal("16.95")
    assert resultado.totales.total_igv == Decimal("3.05")


def test_4_exonerado_igv_cero_acumula_exonerado(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [
                construir_item(
                    precio_unitario="50.00", afectacion_igv=TipoAfectacionIGV.EXONERADO
                )
            ],
        )
    )
    assert resultado.totales.total_igv == Decimal("0.00")
    assert resultado.totales.total_exonerado == Decimal("50.00")
    assert resultado.totales.importe_total == Decimal("50.00")


def test_5_inafecto_igv_cero_acumula_inafecto(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [
                construir_item(
                    precio_unitario="25.00", afectacion_igv=TipoAfectacionIGV.INAFECTO
                )
            ],
        )
    )
    assert resultado.totales.total_igv == Decimal("0.00")
    assert resultado.totales.total_inafecto == Decimal("25.00")
    assert resultado.totales.importe_total == Decimal("25.00")


def test_6_combinacion_gravado_exonerado_inafecto(comprobante_factory, cliente_dni):
    items = [
        construir_item(codigo="P001", precio_unitario="118.00"),
        construir_item(
            codigo="P002",
            descripcion="Pan de Tres Puntas",
            precio_unitario="50.00",
            afectacion_igv=TipoAfectacionIGV.EXONERADO,
        ),
        construir_item(
            codigo="P003",
            descripcion="Agua sin IGV",
            precio_unitario="25.00",
            afectacion_igv=TipoAfectacionIGV.INAFECTO,
        ),
    ]
    resultado = TaxCalculator().calcular(
        comprobante_factory(TipoComprobante.BOLETA, "B001", cliente_dni, items)
    )
    totales = resultado.totales
    assert totales.total_gravado == Decimal("100.00")
    assert totales.total_exonerado == Decimal("50.00")
    assert totales.total_inafecto == Decimal("25.00")
    assert totales.total_exportacion == Decimal("0.00")
    assert totales.total_igv == Decimal("18.00")
    assert totales.total_valor_venta == Decimal("175.00")
    assert totales.total_precio_venta == Decimal("193.00")
    assert totales.importe_total == Decimal("193.00")
    assert sum(item.importe_final for item in resultado.items) == totales.importe_total


def test_7_descuento_valido(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="118.00", descuento="18.00")],
        )
    )
    item = resultado.items[0]
    assert item.importe_bruto == Decimal("118.00")
    assert item.descuento == Decimal("18.00")
    assert item.importe_final == Decimal("100.00")
    assert item.valor_venta == Decimal("84.75")
    assert item.igv == Decimal("15.25")
    assert resultado.totales.total_descuentos == Decimal("18.00")
    assert resultado.totales.importe_total == Decimal("100.00")


def test_exportacion_reconocida_sin_igv(comprobante_factory, cliente_ruc):
    from app.tributacion.domain.enums import Moneda

    comprobante = comprobante_factory(
        TipoComprobante.FACTURA,
        "F001",
        cliente_ruc,
        [
            construir_item(
                precio_unitario="100.00", afectacion_igv=TipoAfectacionIGV.EXPORTACION
            )
        ],
    ).model_copy(update={"moneda": Moneda.USD})
    resultado = TaxCalculator().calcular(comprobante)
    assert resultado.totales.total_igv == Decimal("0.00")
    assert resultado.totales.total_exportacion == Decimal("100.00")


def test_tasa_igv_configurable_10_50(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="110.50", tasa_igv="10.50")],
        )
    )
    item = resultado.items[0]
    assert item.valor_venta == Decimal("100.00")
    assert item.igv == Decimal("10.50")


def test_valor_unitario_sin_igv_se_deriva_del_precio_con_igv(
    comprobante_factory, cliente_dni
):
    """cbc:PriceAmount necesita el valor unitario SIN impuestos."""
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(cantidad="3", precio_unitario="118.00")],
        )
    )
    item = resultado.items[0]
    assert item.precio_unitario == Decimal("118.00")
    assert item.valor_unitario == Decimal("100.00")
    assert item.valor_venta == Decimal("300.00")


def test_valor_unitario_conserva_decimales_en_precio_no_exacto(
    comprobante_factory, cliente_dni
):
    """30.00 / 1.18 no es exacto: el valor unitario no debe truncarse a 2 decimales."""
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="30.00")],
        )
    )
    item = resultado.items[0]
    assert item.valor_unitario == Decimal("25.4237288136")
    assert item.valor_venta == Decimal("25.42")


def test_valor_unitario_exonerado_no_descuenta_igv(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [
                construir_item(
                    precio_unitario="50.00",
                    afectacion_igv=TipoAfectacionIGV.EXONERADO,
                )
            ],
        )
    )
    assert resultado.items[0].valor_unitario == Decimal("50.00")


def test_descuento_se_desagrega_en_valor_venta_e_igv(comprobante_factory, cliente_dni):
    """SUNAT expresa el descuento sobre el valor de venta, no sobre el precio final."""
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="118.00", descuento="18.00")],
        )
    )
    item = resultado.items[0]
    assert item.descuento == Decimal("18.00")
    assert item.descuento_valor_venta == Decimal("15.25")
    assert item.descuento_igv == Decimal("2.75")
    assert item.descuento_valor_venta + item.descuento_igv == item.descuento


def test_descuento_exonerado_no_genera_parte_igv(comprobante_factory, cliente_dni):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [
                construir_item(
                    precio_unitario="50.00",
                    descuento="10.00",
                    afectacion_igv=TipoAfectacionIGV.EXONERADO,
                )
            ],
        )
    )
    item = resultado.items[0]
    assert item.descuento_valor_venta == Decimal("10.00")
    assert item.descuento_igv == Decimal("0.00")


def test_totales_de_descuento_conviven_bruto_y_valor_venta(
    comprobante_factory, cliente_dni
):
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA,
            "B001",
            cliente_dni,
            [construir_item(precio_unitario="118.00", descuento="18.00")],
        )
    )
    totales = resultado.totales
    assert totales.total_descuentos == Decimal("18.00")
    assert totales.total_descuentos_valor_venta == Decimal("15.25")


def test_totales_ubl_cuadran_entre_si(comprobante_factory, cliente_dni):
    """valor venta + IGV = precio venta = importe total."""
    items = [
        construir_item(precio_unitario="118.00"),
        construir_item(
            codigo="P002",
            precio_unitario="50.00",
            afectacion_igv=TipoAfectacionIGV.EXONERADO,
        ),
    ]
    totales = TaxCalculator().calcular(
        comprobante_factory(TipoComprobante.BOLETA, "B001", cliente_dni, items)
    ).totales
    assert totales.total_valor_venta + totales.total_igv == totales.total_precio_venta
    assert totales.total_precio_venta == totales.importe_total
    assert totales.importe_total == Decimal("168.00")


def test_total_gratuito_permanece_en_cero(comprobante_factory, cliente_dni):
    """Reservado: las operaciones gratuitas llegan en un hito posterior."""
    resultado = TaxCalculator().calcular(
        comprobante_factory(
            TipoComprobante.BOLETA, "B001", cliente_dni, [construir_item()]
        )
    )
    assert resultado.totales.total_gratuito == Decimal("0.00")
