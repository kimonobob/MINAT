from fastapi import APIRouter

from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.services.tax_calculator import TaxCalculator

router = APIRouter(prefix="/tributacion", tags=["Tributación"])


@router.post("/calcular", response_model=ComprobanteCalculado)
def calcular_comprobante(comprobante: Comprobante) -> ComprobanteCalculado:
    """Endpoint de desarrollo: calcula tributos de un comprobante no emitido.

    Recibe el borrador del comprobante y devuelve ítems detallados y totales
    recalculados por MINAT; los totales recibidos se ignoran.
    """
    return TaxCalculator().calcular(comprobante)
