from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response

from app.core.config import settings
from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.domain.resumen import ResumenDiario
from app.tributacion.services.tax_calculator import TaxCalculator
from app.tributacion.sunat.cdr import ErrorDeCDR, clasificar, leer_cdr
from app.tributacion.sunat.cliente_soap import (
    URL_BETA,
    URL_PRODUCCION,
    ClienteSunat,
    Credenciales,
    ErrorDeEnvio,
    RechazoSunat,
)
from app.tributacion.sunat.empaquetado import empaquetar, extraer_xml, nombre_zip
from app.tributacion.sunat.firma import (
    CertificadoDigital,
    ErrorDeFirma,
    firmar_xml,
)
from app.tributacion.sunat.resumen_builder import generar_resumen_xml
from app.tributacion.sunat.xml_builder import generar_xml, nombre_archivo, numeracion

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


def _certificado_configurado() -> CertificadoDigital:
    if not settings.CERTIFICATE_PATH:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "No hay certificado configurado. Define CERTIFICATE_PATH y "
                "CERTIFICATE_PASSWORD en el .env; para desarrollo puedes generar "
                "uno con: python -m scripts.certificado_pruebas --ruc <RUC>"
            ),
        )
    try:
        return CertificadoDigital.desde_pfx(
            settings.CERTIFICATE_PATH, settings.CERTIFICATE_PASSWORD or None
        )
    except ErrorDeFirma as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error


@router.post("/enviar")
def enviar_a_sunat(comprobante: Comprobante) -> dict:
    """Calcula, firma, empaqueta y envía el comprobante a SUNAT.

    Devuelve el estado ya interpretado del comprobante y guarda el CDR en
    `storage/cdr/`. Un rechazo responde 422 con el código de SUNAT y, si el
    correlativo quedó quemado, con `reemitir_con_otro_numero`.

    En beta las credenciales son las publicadas por SUNAT ([RUC]MODDATOS);
    en producción hay que definir SUNAT_USER y SUNAT_PASSWORD con una clave
    SOL secundaria.
    """
    certificado = _certificado_configurado()
    calculado = TaxCalculator().calcular(comprobante)
    ruc = comprobante.emisor.ruc

    if settings.SUNAT_ENV == "beta":
        credenciales = Credenciales.beta(ruc)
        url = URL_BETA
    else:
        if not settings.SUNAT_USER or not settings.SUNAT_PASSWORD:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Falta SUNAT_USER y SUNAT_PASSWORD para enviar a produccion",
            )
        credenciales = Credenciales(
            ruc=ruc, usuario=settings.SUNAT_USER, password=settings.SUNAT_PASSWORD
        )
        url = URL_PRODUCCION

    archivo_xml = nombre_archivo(calculado)
    paquete = empaquetar(archivo_xml, firmar_xml(generar_xml(calculado), certificado))

    try:
        respuesta = ClienteSunat(credenciales, url=url).enviar_comprobante(
            nombre_zip(archivo_xml), paquete
        )
    except RechazoSunat as rechazo:
        # Una excepción (códigos 0100-1999) llega como SOAP Fault: el
        # documento no fue informado y se puede reenviar con el mismo número.
        try:
            tipo = clasificar(rechazo.codigo).value
        except ErrorDeCDR:
            tipo = "desconocido"
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "estado": "rechazado",
                "tipo": tipo,
                "codigo": rechazo.codigo,
                "mensaje": rechazo.mensaje,
                "comprobante": numeracion(calculado),
            },
        ) from rechazo
    except ErrorDeEnvio as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    nombre_cdr, cdr = extraer_xml(respuesta.contenido_zip)
    destino = Path("storage/cdr") / respuesta.nombre_zip
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(respuesta.contenido_zip)

    constancia = leer_cdr(cdr)
    cuerpo = {
        "estado": constancia.estado.value,
        "aceptado": constancia.aceptado,
        "codigo": constancia.codigo,
        "descripcion": constancia.descripcion,
        "comprobante": constancia.comprobante,
        "ambiente": settings.SUNAT_ENV,
        "observaciones": [
            {"codigo": o.codigo, "descripcion": o.descripcion} for o in constancia.observaciones
        ],
        "archivo": archivo_xml,
        "cdr": {"archivo": nombre_cdr, "guardado_en": str(destino)},
    }

    if not constancia.aceptado:
        # El comprobante NO quedó registrado. En facturas el correlativo ya
        # se considera usado: hay que emitir uno nuevo, no reintentar.
        cuerpo["reemitir_con_otro_numero"] = constancia.consume_numeracion(comprobante.tipo)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=cuerpo)

    return cuerpo


def _credenciales_y_url() -> tuple[Credenciales, str]:
    """Elige ambiente y credenciales segun SUNAT_ENV."""
    ruc = settings.SUNAT_RUC
    if settings.SUNAT_ENV == "beta":
        return Credenciales.beta(ruc), URL_BETA
    if not settings.SUNAT_USER or not settings.SUNAT_PASSWORD:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Falta SUNAT_USER y SUNAT_PASSWORD para enviar a produccion",
        )
    return (
        Credenciales(ruc=ruc, usuario=settings.SUNAT_USER, password=settings.SUNAT_PASSWORD),
        URL_PRODUCCION,
    )


@router.post("/resumen")
def enviar_resumen_diario(resumen: ResumenDiario) -> dict:
    """Envía el resumen diario de boletas y devuelve el ticket.

    Las boletas no se informan una por una: van agrupadas en el resumen del
    día. El envío es asíncrono, así que SUNAT responde un ticket y la
    constancia se recoge después con `GET /tributacion/ticket/{ticket}`.
    """
    certificado = _certificado_configurado()
    credenciales = Credenciales.beta(resumen.emisor.ruc)
    url = URL_BETA
    if settings.SUNAT_ENV != "beta":
        if not settings.SUNAT_USER or not settings.SUNAT_PASSWORD:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Falta SUNAT_USER y SUNAT_PASSWORD para enviar a produccion",
            )
        credenciales = Credenciales(
            ruc=resumen.emisor.ruc,
            usuario=settings.SUNAT_USER,
            password=settings.SUNAT_PASSWORD,
        )
        url = URL_PRODUCCION

    archivo = resumen.nombre_archivo
    paquete = empaquetar(archivo, firmar_xml(generar_resumen_xml(resumen), certificado))
    try:
        ticket = ClienteSunat(credenciales, url=url).enviar_resumen(nombre_zip(archivo), paquete)
    except RechazoSunat as rechazo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"codigo": rechazo.codigo, "mensaje": rechazo.mensaje},
        ) from rechazo
    except ErrorDeEnvio as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    return {
        "ticket": ticket,
        "resumen": resumen.identificador,
        "archivo": archivo,
        "comprobantes": len(resumen.lineas),
        "ambiente": settings.SUNAT_ENV,
    }


@router.get("/ticket/{ticket}")
def consultar_ticket(ticket: str) -> dict:
    """Consulta un envío asíncrono y devuelve la constancia si ya está lista."""
    credenciales, url = _credenciales_y_url()
    try:
        respuesta = ClienteSunat(credenciales, url=url).consultar_ticket(ticket)
    except RechazoSunat as rechazo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"codigo": rechazo.codigo, "mensaje": rechazo.mensaje},
        ) from rechazo
    except ErrorDeEnvio as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    if not respuesta.listo:
        return {"ticket": ticket, "estado": "en_proceso", "listo": False}

    nombre_cdr, cdr = extraer_xml(respuesta.contenido_zip)
    destino = Path("storage/cdr") / f"R-{ticket}.zip"
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(respuesta.contenido_zip)

    constancia = leer_cdr(cdr)
    return {
        "ticket": ticket,
        "listo": True,
        "estado": constancia.estado.value,
        "aceptado": constancia.aceptado,
        "codigo": constancia.codigo,
        "descripcion": constancia.descripcion,
        "observaciones": [
            {"codigo": o.codigo, "descripcion": o.descripcion} for o in constancia.observaciones
        ],
        "cdr": {"archivo": nombre_cdr, "guardado_en": str(destino)},
    }
