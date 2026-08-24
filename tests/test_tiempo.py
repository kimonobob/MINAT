"""La fecha de emisión es un dato tributario, no el reloj del servidor."""

from datetime import timedelta

from app.tributacion.domain.comprobante import Comprobante
from app.tributacion.domain.tiempo import (
    ahora_peru,
    fecha_emision_peru,
    hora_emision_peru,
)


def test_ahora_peru_usa_desfase_utc_menos_cinco():
    assert ahora_peru().utcoffset() == timedelta(hours=-5)


def test_fecha_y_hora_provienen_de_la_misma_marca_peruana():
    assert fecha_emision_peru() == ahora_peru().date()
    assert hora_emision_peru().microsecond == 0


def test_comprobante_sin_fecha_explicita_usa_hora_peruana(
    empresa, establecimiento, cliente_dni
):
    from tests.conftest import construir_item
    from app.tributacion.domain.enums import TipoComprobante

    comprobante = Comprobante(
        tipo=TipoComprobante.BOLETA,
        serie="B001",
        numero=1,
        emisor=empresa,
        establecimiento=establecimiento,
        cliente=cliente_dni,
        items=[construir_item()],
    )
    assert comprobante.fecha_emision == fecha_emision_peru()
