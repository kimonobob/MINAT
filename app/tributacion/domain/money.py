from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Annotated

from pydantic import BeforeValidator

PRECISION_MONETARIA = Decimal("0.01")
CERO = Decimal("0.00")
CIEN = Decimal("100")
UNO = Decimal("1")


def a_decimal(valor: Decimal | int | str) -> Decimal:
    """Convierte a Decimal sin pasar nunca por float."""
    if isinstance(valor, Decimal):
        return valor
    try:
        return Decimal(str(valor))
    except InvalidOperation as error:
        raise ValueError(f"Valor numérico inválido: {valor!r}") from error


def money(valor: Decimal | int | str) -> Decimal:
    """Redondea importes monetarios a 2 decimales con ROUND_HALF_UP.

    Punto centralizado de redondeo: los cálculos internos conservan precisión
    y solo se redondean los importes finales que correspondan.
    """
    return a_decimal(valor).quantize(PRECISION_MONETARIA, rounding=ROUND_HALF_UP)


def factor_desde_porcentaje(porcentaje: Decimal | int | str) -> Decimal:
    """Convierte una tasa en porcentaje (18.00) a factor decimal (0.18)."""
    return a_decimal(porcentaje) / CIEN


PRECISION_UNITARIA = Decimal("0.0000000001")


def unitario(valor: Decimal | int | str) -> Decimal:
    """Redondea valores unitarios a 10 decimales.

    SUNAT admite para el valor de venta unitario (cbc:PriceAmount) el formato
    n(12,10): hasta 12 enteros y 10 decimales. Se mantiene esa precisión para
    no perder exactitud al derivar el valor unitario desde el precio con IGV.
    """
    return a_decimal(valor).quantize(PRECISION_UNITARIA, rounding=ROUND_HALF_UP)


def _rechazar_float(valor: object) -> object:
    """Bloquea los float antes de que Pydantic los convierta a Decimal.

    Un JSON number como 0.30000000000000004 se parsea como float y conserva el
    error binario incluso al pasar a Decimal. MINAT exige que los importes
    viajen como texto ("30.00") o como entero, nunca como decimal JSON.
    """
    if isinstance(valor, float):
        raise ValueError(
            "Los importes deben enviarse como texto (\"30.00\") o entero, nunca "
            "como decimal JSON: el punto flotante introduce errores de redondeo"
        )
    return valor


ImporteDecimal = Annotated[Decimal, BeforeValidator(_rechazar_float)]
