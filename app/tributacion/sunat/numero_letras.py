"""Monto en letras para la leyenda 1000 (catálogo 52).

SUNAT exige la leyenda con el importe total escrito. El campo es an..100 y la
guía no fija una redacción única: en el mismo documento aparecen
"SON MIL SEISCIENTOS SESENTA Y 60/100" y "MIL OCHOCIENTOS CINCUENTA Y OCHO
CON 59/100 Soles". MINAT usa la forma más extendida en el mercado peruano:

    SON MIL SEISCIENTOS SESENTA CON 60/100 SOLES
"""

from decimal import Decimal

from app.tributacion.domain.enums import Moneda
from app.tributacion.domain.money import money

# fmt: off
# Las tablas se leen mejor agrupadas que con un elemento por línea.
_UNIDADES = (
    "", "UNO", "DOS", "TRES", "CUATRO", "CINCO", "SEIS", "SIETE", "OCHO", "NUEVE",
    "DIEZ", "ONCE", "DOCE", "TRECE", "CATORCE", "QUINCE", "DIECISEIS",
    "DIECISIETE", "DIECIOCHO", "DIECINUEVE", "VEINTE", "VEINTIUNO", "VEINTIDOS",
    "VEINTITRES", "VEINTICUATRO", "VEINTICINCO", "VEINTISEIS", "VEINTISIETE",
    "VEINTIOCHO", "VEINTINUEVE",
)
_DECENAS = (
    "", "", "VEINTE", "TREINTA", "CUARENTA", "CINCUENTA", "SESENTA", "SETENTA",
    "OCHENTA", "NOVENTA",
)
_CENTENAS = (
    "", "CIENTO", "DOSCIENTOS", "TRESCIENTOS", "CUATROCIENTOS", "QUINIENTOS",
    "SEISCIENTOS", "SETECIENTOS", "OCHOCIENTOS", "NOVECIENTOS",
)
# fmt: on

NOMBRE_MONEDA = {
    Moneda.PEN: "SOLES",
    Moneda.USD: "DOLARES AMERICANOS",
}

_LIMITE = 1_000_000_000_000  # n(12,2): hasta 12 dígitos enteros
LARGO_MAXIMO_LEYENDA = 100  # cbc:Note es an..100


def _hasta_999(numero: int, apocope: bool = False) -> str:
    """Convierte 1..999. Con apocope, 1 -> UN y 21 -> VEINTIUN (UN MIL, VEINTIUN MIL)."""
    if numero == 100:
        return "CIEN"
    centena, resto = divmod(numero, 100)
    partes: list[str] = []
    if centena:
        partes.append(_CENTENAS[centena])
    if resto:
        if resto < 30:
            palabra = _UNIDADES[resto]
            if apocope and resto == 1:
                palabra = "UN"
            elif apocope and resto == 21:
                palabra = "VEINTIUN"
            partes.append(palabra)
        else:
            decena, unidad = divmod(resto, 10)
            if unidad:
                sufijo = "UN" if (apocope and unidad == 1) else _UNIDADES[unidad]
                partes.append(f"{_DECENAS[decena]} Y {sufijo}")
            else:
                partes.append(_DECENAS[decena])
    return " ".join(partes)


def _hasta_999_999(numero: int, apocope: bool = False) -> str:
    miles, resto = divmod(numero, 1000)
    partes: list[str] = []
    if miles == 1:
        partes.append("MIL")
    elif miles:
        partes.append(f"{_hasta_999(miles, apocope=True)} MIL")
    if resto:
        partes.append(_hasta_999(resto, apocope=apocope))
    return " ".join(partes)


def entero_en_letras(numero: int) -> str:
    """Escribe un entero no negativo en palabras (mayúsculas, sin tildes)."""
    if numero < 0:
        raise ValueError("El monto en letras no admite negativos")
    if numero >= _LIMITE:
        raise ValueError(f"Monto fuera del formato n(12,2): {numero}")
    if numero == 0:
        return "CERO"

    millones, resto = divmod(numero, 1_000_000)
    partes: list[str] = []
    if millones == 1:
        partes.append("UN MILLON")
    elif millones:
        partes.append(f"{_hasta_999_999(millones, apocope=True)} MILLONES")
    if resto:
        partes.append(_hasta_999_999(resto))
    return " ".join(partes)


def monto_en_letras(importe: Decimal, moneda: Moneda) -> str:
    """Genera la leyenda 1000 a partir del importe total del comprobante.

    SUNAT define cbc:Note como an..100. Si la leyenda se pasa de ese largo el
    XML sería rechazado, así que se falla aquí con un mensaje claro en lugar
    de dejar que reviente contra el validador de SUNAT.
    """
    redondeado = money(importe)
    if redondeado < 0:
        raise ValueError("El monto en letras no admite negativos")
    entero = int(redondeado)
    centimos = int((redondeado - entero) * 100)
    leyenda = f"SON {entero_en_letras(entero)} CON {centimos:02d}/100 {NOMBRE_MONEDA[moneda]}"
    if len(leyenda) > LARGO_MAXIMO_LEYENDA:
        raise ValueError(
            f"La leyenda del monto en letras ocupa {len(leyenda)} caracteres y SUNAT "
            f"admite {LARGO_MAXIMO_LEYENDA} (cbc:Note es an..100). Importe: {redondeado}"
        )
    return leyenda
