from fastapi import APIRouter
from fastapi.responses import Response

from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat.xml_builder import generar_xml, nombre_archivo

router = APIRouter(prefix="/tributacion", tags=["Tributación"])


@router.post("/calcular", response_model=ComprobanteCalculado)
def calcular_comprobante(comprobante: Comprobante) -> ComprobanteCalculado:
    """Endpoint de desarrollo: calcula tributos de un comprobante no emitido.

    Recibe el borrador del comprobante y devuelve ítems detallados y totales
    recalculados por MINAT; los totales recibidos se ignoran.
    """
    return TaxCalculator().calcular(comprobante)


@router.post(
    "/xml",
    response_class=Response,
    responses={200: {"content": {"application/xml": {}}}},
)
def generar_xml_comprobante(comprobante: Comprobante) -> Response:
    """Genera el XML UBL 2.1 del comprobante (sin firmar).

    El documento sale con el contenedor ext:UBLExtensions vacío: la firma
    digital se incorpora en el Hito 4. El nombre de archivo SUNAT viaja en
    la cabecera Content-Disposition.
    """
    calculado = TaxCalculator().calcular(comprobante)
    archivo = nombre_archivo(calculado)
    return Response(
        content=generar_xml(calculado),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{archivo}"'},
    )
