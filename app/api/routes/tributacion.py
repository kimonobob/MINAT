"""Emisión de comprobantes, siempre a nombre del negocio autenticado."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from pydantic import ValidationError

from app.api.dependencias import NegocioActual, Sesion
from app.core.config import settings
from app.negocios.comprobantes import registrar
from app.negocios.modelos import Negocio
from app.negocios.servicio import (
    ErrorDeNegocio,
    reservar_correlativo,
    ultimo_correlativo,
)
from app.tributacion.domain.comprobante import Comprobante, ComprobanteCalculado
from app.tributacion.domain.resumen import ResumenDiario
from app.tributacion.domain.solicitud import SolicitudComprobante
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
from app.tributacion.sunat.firma import CertificadoDigital, ErrorDeFirma, firmar_xml
from app.tributacion.sunat.resumen_builder import generar_resumen_xml
from app.tributacion.sunat.xml_builder import generar_xml, nombre_archivo, numeracion

router = APIRouter(prefix="/tributacion", tags=["Tributación"])


# --- piezas compartidas ----------------------------------------------------


def _componer(negocio: Negocio, solicitud: SolicitudComprobante, numero: int) -> Comprobante:
    """Arma el comprobante: lo del negocio + lo de la solicitud.

    El emisor, el establecimiento y el número los pone MINAT. La caja solo
    aporta qué se vendió y a quién.

    Las reglas del dominio (serie que no corresponde al tipo, factura sin
    RUC…) se traducen a 422: son datos que el emisor puede corregir, no
    fallos del servicio.
    """
    try:
        return _construir(negocio, solicitud, numero)
    except (ValidationError, ValueError) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error


def _construir(negocio: Negocio, solicitud: SolicitudComprobante, numero: int) -> Comprobante:
    return Comprobante(
        tipo=solicitud.tipo,
        serie=solicitud.serie,
        numero=numero,
        moneda=solicitud.moneda,
        tipo_operacion=solicitud.tipo_operacion,
        forma_pago=solicitud.forma_pago,
        emisor=negocio.como_emisor(),
        establecimiento=negocio.establecimiento_principal(),
        cliente=solicitud.cliente,
        items=solicitud.items,
        observaciones=solicitud.observaciones,
    )


def _previsualizar(
    negocio: Negocio, sesion: Sesion, solicitud: SolicitudComprobante
) -> ComprobanteCalculado:
    """Compone el comprobante SIN consumir el correlativo.

    Muestra el número que *tocaría*, para que la vista previa coincida con
    lo que se emitiría. Reservarlo aquí dejaría un hueco cada vez que
    alguien recalcula un pedido.
    """
    try:
        siguiente = ultimo_correlativo(sesion, negocio, solicitud.tipo, solicitud.serie) + 1
    except ErrorDeNegocio as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    return TaxCalculator().calcular(_componer(negocio, solicitud, siguiente))


def _emitir(
    negocio: Negocio, sesion: Sesion, solicitud: SolicitudComprobante
) -> ComprobanteCalculado:
    """Compone el comprobante consumiendo el correlativo de verdad."""
    try:
        numero = reservar_correlativo(sesion, negocio, solicitud.tipo, solicitud.serie)
    except ErrorDeNegocio as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error
    return TaxCalculator().calcular(_componer(negocio, solicitud, numero))


def _certificado_de(negocio: Negocio) -> CertificadoDigital:
    """Certificado del negocio.

    Cada inquilino firma con el suyo; nunca se comparte. Si el negocio aún
    no lo tiene cargado se usa el del `.env`, que es una comodidad de
    desarrollo y no debería sobrevivir a la primera instalación real.
    """
    ruta = negocio.certificado_ruta or settings.CERTIFICATE_PATH
    clave = negocio.certificado_password or settings.CERTIFICATE_PASSWORD
    if not ruta:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"El negocio {negocio.ruc} no tiene certificado digital cargado. "
                "Para desarrollo puedes generar uno con: "
                "python -m scripts.certificado_pruebas --ruc <RUC>"
            ),
        )
    try:
        return CertificadoDigital.desde_pfx(ruta, clave or None)
    except ErrorDeFirma as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error


def _conexion(negocio: Negocio) -> tuple[Credenciales, str]:
    """Credenciales SOL del negocio y ambiente al que se envía."""
    if settings.SUNAT_ENV == "beta":
        return Credenciales.beta(negocio.ruc), URL_BETA
    usuario = negocio.sunat_usuario or settings.SUNAT_USER
    password = negocio.sunat_password or settings.SUNAT_PASSWORD
    if not usuario or not password:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                f"El negocio {negocio.ruc} no tiene clave SOL configurada; "
                "sin ella no se puede emitir en producción"
            ),
        )
    return (
        Credenciales(ruc=negocio.ruc, usuario=usuario, password=password),
        URL_PRODUCCION,
    )


def _guardar_cdr(nombre: str, contenido: bytes, negocio: Negocio) -> Path:
    """Cada negocio guarda lo suyo en su propia carpeta."""
    destino = Path("storage/cdr") / negocio.ruc / nombre
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(contenido)
    return destino


def _archivo(calculado: ComprobanteCalculado) -> tuple[str, str]:
    xml = nombre_archivo(calculado)
    return xml, nombre_zip(xml)


# --- vista previa ----------------------------------------------------------


@router.post("/calcular", response_model=ComprobanteCalculado)
def calcular_comprobante(
    solicitud: SolicitudComprobante, negocio: NegocioActual, sesion: Sesion
) -> ComprobanteCalculado:
    """Calcula el comprobante sin emitirlo ni consumir numeración."""
    return _previsualizar(negocio, sesion, solicitud)


@router.post(
    "/xml",
    response_class=Response,
    responses={200: {"content": {"application/xml": {}}}},
)
def generar_xml_comprobante(
    solicitud: SolicitudComprobante, negocio: NegocioActual, sesion: Sesion
) -> Response:
    """XML UBL 2.1 sin firmar. Vista previa: no consume numeración."""
    calculado = _previsualizar(negocio, sesion, solicitud)
    archivo, _ = _archivo(calculado)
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
def generar_xml_firmado(
    solicitud: SolicitudComprobante, negocio: NegocioActual, sesion: Sesion
) -> Response:
    """XML firmado con el certificado del negocio. No consume numeración."""
    certificado = _certificado_de(negocio)
    calculado = _previsualizar(negocio, sesion, solicitud)
    archivo, _ = _archivo(calculado)
    return Response(
        content=firmar_xml(generar_xml(calculado), certificado),
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{archivo}"'},
    )


# --- emisión ---------------------------------------------------------------


@router.post("/enviar")
def enviar_a_sunat(solicitud: SolicitudComprobante, negocio: NegocioActual, sesion: Sesion) -> dict:
    """Emite el comprobante y lo envía a SUNAT.

    Aquí sí se consume el correlativo. Si el envío falla, el número queda
    gastado: es preferible un hueco en la numeración, que SUNAT admite, a
    un duplicado, que rechaza.
    """
    certificado = _certificado_de(negocio)
    credenciales, url = _conexion(negocio)
    calculado = _emitir(negocio, sesion, solicitud)
    archivo, paquete_nombre = _archivo(calculado)
    paquete = empaquetar(archivo, firmar_xml(generar_xml(calculado), certificado))

    try:
        respuesta = ClienteSunat(credenciales, url=url).enviar_comprobante(paquete_nombre, paquete)
    except RechazoSunat as rechazo:
        try:
            tipo = clasificar(rechazo.codigo).value
        except ErrorDeCDR:
            tipo = "desconocido"
        fila = registrar(negocio, calculado, constancia=None)
        fila.estado = "rechazado"
        fila.codigo_sunat = rechazo.codigo
        fila.descripcion_sunat = rechazo.mensaje[:500]
        sesion.add(fila)
        sesion.commit()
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
        # El comprobante se emitió y consumió su número, pero SUNAT no lo
        # tiene. Queda registrado como pendiente para que el panel lo muestre
        # y se pueda reintentar; perderlo de vista sería mucho peor.
        sesion.add(registrar(negocio, calculado, constancia=None))
        sesion.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    nombre_cdr, cdr = extraer_xml(respuesta.contenido_zip)
    destino = _guardar_cdr(respuesta.nombre_zip, respuesta.contenido_zip, negocio)
    constancia = leer_cdr(cdr)
    sesion.add(registrar(negocio, calculado, constancia, cdr_archivo=str(destino)))
    sesion.commit()

    cuerpo = {
        "estado": constancia.estado.value,
        "aceptado": constancia.aceptado,
        "codigo": constancia.codigo,
        "descripcion": constancia.descripcion,
        "comprobante": constancia.comprobante or numeracion(calculado),
        "ambiente": settings.SUNAT_ENV,
        "observaciones": [
            {"codigo": o.codigo, "descripcion": o.descripcion} for o in constancia.observaciones
        ],
        "archivo": archivo,
        "cdr": {"archivo": nombre_cdr, "guardado_en": str(destino)},
    }
    if not constancia.aceptado:
        cuerpo["reemitir_con_otro_numero"] = constancia.consume_numeracion(solicitud.tipo)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=cuerpo)
    return cuerpo


# --- resumen diario --------------------------------------------------------


@router.post("/resumen")
def enviar_resumen_diario(resumen: ResumenDiario, negocio: NegocioActual) -> dict:
    """Envía el resumen diario de boletas y devuelve el ticket.

    El emisor del resumen se reemplaza por el del negocio autenticado: un
    negocio no puede resumir las boletas de otro.
    """
    certificado = _certificado_de(negocio)
    credenciales, url = _conexion(negocio)
    resumen = resumen.model_copy(update={"emisor": negocio.como_emisor()})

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
def consultar_ticket(ticket: str, negocio: NegocioActual) -> dict:
    """Consulta un envío asíncrono y devuelve la constancia si ya está lista."""
    credenciales, url = _conexion(negocio)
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
    destino = _guardar_cdr(f"R-{ticket}.zip", respuesta.contenido_zip, negocio)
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
