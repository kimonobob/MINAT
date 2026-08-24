from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response

from app.core.config import settings
from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat.firma import (
    CertificadoDigital,
    ErrorDeFirma,
    firmar_xml,
)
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


@router.post(
    "/xml/firmado",
    response_class=Response,
    responses={200: {"content": {"application/xml": {}}}},
)
def generar_xml_firmado(comprobante: Comprobante) -> Response:
    """Genera el XML UBL 2.1 y lo firma digitalmente (XAdES-BES).

    Requiere CERTIFICATE_PATH y CERTIFICATE_PASSWORD configurados. Para
    desarrollar sin comprar un certificado:

        python -m scripts.certificado_pruebas --ruc <tu RUC>
    """
    if not settings.CERTIFICATE_PATH:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "No hay certificado configurado. Define CERTIFICATE_PATH y "
                "CERTIFICATE_PASSWORD en el .env; para desarrollo puedes generar "
                "uno con: python -m scripts.certificado_pruebas --ruc <RUC>"
            ),
        )
    calculado = TaxCalculator().calcular(comprobante)
    try:
        certificado = CertificadoDigital.desde_pfx(
            settings.CERTIFICATE_PATH, settings.CERTIFICATE_PASSWORD or None
        )
        firmado = firmar_xml(generar_xml(calculado), certificado)
    except ErrorDeFirma as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    archivo = nombre_archivo(calculado)
    return Response(
        content=firmado,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{archivo}"'},
    )
