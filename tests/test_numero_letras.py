"""Leyenda 1000 (catálogo 52): el importe total escrito en palabras."""

import re
from decimal import Decimal

import pytest

from app.tributacion.domain.enums import Moneda
from app.tributacion.sunat.numero_letras import entero_en_letras, monto_en_letras


@pytest.mark.parametrize(
    ("numero", "esperado"),
    [
        (0, "CERO"),
        (1, "UNO"),
        (15, "QUINCE"),
        (21, "VEINTIUNO"),
        (30, "TREINTA"),
        (31, "TREINTA Y UNO"),
        (100, "CIEN"),
        (101, "CIENTO UNO"),
        (200, "DOSCIENTOS"),
        (500, "QUINIENTOS"),
        (999, "NOVECIENTOS NOVENTA Y NUEVE"),
        (1000, "MIL"),
        (1001, "MIL UNO"),
        (21000, "VEINTIUN MIL"),
        (1_000_000, "UN MILLON"),
        (2_500_000, "DOS MILLONES QUINIENTOS MIL"),
    ],
)
def test_entero_en_letras(numero, esperado):
    assert entero_en_letras(numero) == esperado


def test_reproduce_el_ejemplo_de_la_guia_sunat():
    """La guía oficial escribe 1858.59 como MIL OCHOCIENTOS CINCUENTA Y OCHO CON 59/100."""
    assert monto_en_letras(Decimal("1858.59"), Moneda.PEN) == (
        "SON MIL OCHOCIENTOS CINCUENTA Y OCHO CON 59/100 SOLES"
    )


def test_monto_en_soles_y_dolares():
    assert monto_en_letras(Decimal("118.00"), Moneda.PEN) == (
        "SON CIENTO DIECIOCHO CON 00/100 SOLES"
    )
    assert monto_en_letras(Decimal("45.90"), Moneda.USD) == (
        "SON CUARENTA Y CINCO CON 90/100 DOLARES AMERICANOS"
    )


def test_centimos_siempre_con_dos_digitos():
    assert monto_en_letras(Decimal("7.05"), Moneda.PEN).endswith("CON 05/100 SOLES")
    assert monto_en_letras(Decimal("7.50"), Moneda.PEN).endswith("CON 50/100 SOLES")


def test_leyenda_de_un_comprobante_real_cabe_en_an_100():
    """SUNAT limita cbc:Note a 100 caracteres."""
    for importe in ("30.00", "1858.59", "99999.99", "999999.99"):
        assert len(monto_en_letras(Decimal(importe), Moneda.USD)) <= 100


def test_leyenda_demasiado_larga_falla_en_minat_y_no_en_sunat():
    """Mejor un error claro aquí que un rechazo críptico del validador SUNAT."""
    with pytest.raises(ValueError, match=re.escape("an..100")):
        monto_en_letras(Decimal("999999999.99"), Moneda.USD)


def test_monto_negativo_falla():
    with pytest.raises(ValueError):
        monto_en_letras(Decimal("-1.00"), Moneda.PEN)


def test_monto_fuera_del_formato_n12_falla():
    with pytest.raises(ValueError):
        entero_en_letras(1_000_000_000_000)
