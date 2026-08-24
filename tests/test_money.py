from decimal import Decimal

import pytest

from app.tributacion.domain.money import factor_desde_porcentaje, money


def test_redondeo_half_up_al_centimo():
    assert money(Decimal("12.345")) == Decimal("12.35")
    assert money(Decimal("12.344")) == Decimal("12.34")
    assert money(Decimal("1.005")) == Decimal("1.01")


def test_money_acepta_string_e_int():
    assert money("30") == Decimal("30.00")
    assert money(20) == Decimal("20.00")


def test_valor_invalido_lanza_error():
    with pytest.raises(ValueError):
        money("abc")


def test_factor_desde_porcentaje():
    assert factor_desde_porcentaje(Decimal("18.00")) == Decimal("0.18")
    assert factor_desde_porcentaje("10.50") == Decimal("0.105")


def test_importe_decimal_rechaza_float():
    """Regla fundamental: los importes nunca pasan por float."""
    from pydantic import ValidationError

    from app.tributacion.domain.enums import TipoAfectacionIGV, UnidadMedida
    from app.tributacion.domain.item import ComprobanteItem

    with pytest.raises(ValidationError) as error:
        ComprobanteItem(
            codigo="P001",
            descripcion="Lomo Saltado",
            unidad_medida=UnidadMedida.NIU,
            cantidad=Decimal("1"),
            precio_unitario=0.1 + 0.2,
            afectacion_igv=TipoAfectacionIGV.GRAVADO,
        )
    assert "punto flotante" in str(error.value)


def test_importe_decimal_acepta_texto_y_entero():
    from app.tributacion.domain.enums import TipoAfectacionIGV, UnidadMedida
    from app.tributacion.domain.item import ComprobanteItem

    item = ComprobanteItem(
        codigo="P001",
        descripcion="Lomo Saltado",
        unidad_medida=UnidadMedida.NIU,
        cantidad=3,
        precio_unitario="30.00",
        afectacion_igv=TipoAfectacionIGV.GRAVADO,
    )
    assert item.cantidad == Decimal("3")
    assert item.precio_unitario == Decimal("30.00")
