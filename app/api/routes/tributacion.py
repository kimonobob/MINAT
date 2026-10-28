"""Emisión de comprobantes, siempre a nombre del negocio autenticado."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import Response

from app.api.dependencias import NegocioActual, Sesion
from app.core.config import settings
from app.core.registro import obtener
from app.negocios.comprobantes import (
    confirmar_resumen,
    liberar_ticket,
    marcar_en_ticket,
)
from app.negocios.consultas import (
    boletas_por_informar,
)
from app.negocios.resumenes import (
    ErrorDeResumen,
    anotar_ticket,
    cerrar_resumen,
    registrar_envio,
    resumen_del_ticket,
)
from app.tributacion import reintento
from app.tributacion.almacen import guardar_cdr
from app.tributacion.domain.comprobante import ComprobanteCalculado
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.domain.resumen import LineaResumen, ResumenDiario
from app.tributacion.domain.solicitud import (
    SolicitudComprobante,
    SolicitudNotaCredito,
)
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.emision import (
    archivo_de,
    certificado_de,
    conexion,
    emitir,
    emitir_la_nota,
    firmar_enviar_y_registrar,
    original_de,
    previsualizar,
    turno,
    ya_emitida,
)
from app.tributacion.sunat.cdr import ErrorDeCDR, discrepancia_de_resumen, leer_cdr
from app.tributacion.sunat.cliente_soap import (
    ErrorDeEnvio,
    RechazoSunat,
    cliente_para,
)
from app.tributacion.sunat.empaquetado import (
    ErrorDeEmpaquetado,
    empaquetar,
    extraer_xml,
    nombre_zip,
)
from app.tributacion.sunat.firma import firmar_xml
from app.tributacion.sunat.resumen_builder import generar_resumen_xml
from app.tributacion.sunat.xml_builder import generar_xml

router = APIRouter(prefix="/tributacion", tags=["Tributación"])

registro = obtener("tributacion")


# --- piezas compartidas ----------------------------------------------------


# --- vista previa ----------------------------------------------------------


@router.post("/calcular", response_model=ComprobanteCalculado)
def calcular_comprobante(
    solicitud: SolicitudComprobante, negocio: NegocioActual, sesion: Sesion
) -> ComprobanteCalculado:
    """Calcula el comprobante sin emitirlo ni consumir numeración."""
    return previsualizar(negocio, sesion, solicitud)


@router.post(
    "/xml",
    response_class=Response,
    responses={200: {"content": {"application/xml": {}}}},
)
def generar_xml_comprobante(
    solicitud: SolicitudComprobante, negocio: NegocioActual, sesion: Sesion
) -> Response:
    """XML UBL 2.1 sin firmar. Vista previa: no consume numeración."""
    calculado = previsualizar(negocio, sesion, solicitud)
    archivo, _ = archivo_de(calculado)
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
    certificado = certificado_de(negocio)
    calculado = previsualizar(negocio, sesion, solicitud)
    archivo, _ = archivo_de(calculado)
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

    Si la solicitud trae `referencia_externa` y ya hay un comprobante con
    esa referencia, se devuelve ese mismo y no se emite nada: reintentar
    tiene que ser inofensivo.
    """
    repetida = ya_emitida(negocio, sesion, solicitud.referencia_externa)
    if repetida is not None:
        return repetida

    with turno(negocio, sesion, solicitud.referencia_externa):
        certificado = certificado_de(negocio)
        credenciales, url = conexion(negocio)
        calculado = emitir(negocio, sesion, solicitud)
        return firmar_enviar_y_registrar(
            negocio,
            sesion,
            calculado,
            certificado,
            credenciales,
            url,
            referencia_externa=solicitud.referencia_externa,
        )


@router.post("/pendientes/reintentar")
def reintentar_pendientes(negocio: NegocioActual, sesion: Sesion) -> dict:
    """Vuelve a mandar a SUNAT lo que se emitió y no llegó.

    Con el mismo número y el mismo archivo firmado: no emite nada nuevo. En
    producción, antes de reenviar le pregunta a SUNAT si ya lo tenía, para
    recuperar su constancia en vez de chocar contra un "ya registrado".

    MINAT ya lo hace solo cada pocos minutos; esto es para no esperar.
    """
    try:
        resultados = reintento.reintentar_pendientes(sesion, negocio, a_pedido=True)
    except reintento.ReintentoEnCurso as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return reintento.informe(sesion, negocio, resultados)


# --- resumen diario --------------------------------------------------------


# --- notas de crédito ------------------------------------------------------


@router.post("/nota-credito")
def emitir_nota_credito(
    solicitud: SolicitudNotaCredito, negocio: NegocioActual, sesion: Sesion
) -> dict:
    """Anula o corrige un comprobante ya emitido, y manda la nota a SUNAT.

    Un comprobante electrónico aceptado no se borra ni se edita. Esto es lo
    único que existe para deshacerlo: otro documento, con su propia
    numeración, que apunta al primero y dice qué le pasó.

    La nota va en una serie del mismo tipo que el documento que corrige y
    lleva su propio correlativo, independiente del de las ventas.
    """
    repetida = ya_emitida(negocio, sesion, solicitud.referencia_externa)
    if repetida is not None:
        return repetida

    original = original_de(negocio, sesion, solicitud)
    with turno(negocio, sesion, solicitud.referencia_externa):
        return emitir_la_nota(negocio, sesion, solicitud, original)


def _tasa_con_que_se_emitio(fila, negocio) -> Decimal:
    """La tasa del IGV de esa boleta, leída de sus propias líneas.

    No la tasa de HOY del negocio: si cambió entre la venta y el resumen, el
    resumen tiene que decir la que se cobró. Solo si la boleta no guardó sus
    líneas (registros muy antiguos) se usa la del negocio.
    """
    tasas = {Decimal(item["tasa_igv"]) for item in fila.items if item.get("tasa_igv")}
    return tasas.pop() if len(tasas) == 1 else negocio.tasa_igv


@router.post("/resumen/dia")
def resumir_el_dia(
    negocio: NegocioActual,
    sesion: Sesion,
    dia: Annotated[date | None, Query(description="Por defecto, hoy")] = None,
) -> dict:
    """Informa a SUNAT las boletas de un día, sin que nadie las liste.

    Existe porque el otro endpoint pide el resumen ya armado —con cada
    boleta, su cliente y sus totales— y eso obliga a que la caja
    reconstruya lo que MINAT ya tiene guardado. Reconstruirlo es la forma
    más fácil de informar un importe distinto al que se emitió.

    Acá la caja solo dice "cerré el día". Las boletas salen del registro,
    que es la única fuente que coincide con lo que SUNAT ya recibió.

    Si no hay nada que informar, no se envía nada y se dice: mandar un
    resumen vacío gasta un correlativo para nada.
    """
    jornada = dia or fecha_emision_peru()
    boletas = boletas_por_informar(sesion, negocio, jornada)
    if not boletas:
        return {
            "fecha": jornada.isoformat(),
            "informadas": 0,
            "detalle": "No hay boletas pendientes de informar en esa fecha.",
        }

    resumen = ResumenDiario(
        emisor=negocio.como_emisor(),
        fecha_emision=jornada,
        fecha_generacion=fecha_emision_peru(),
        correlativo=1,  # lo reemplaza el registro, igual que el de una boleta
        lineas=[
            LineaResumen(
                tipo=TipoComprobante(fila.tipo),
                serie=fila.serie,
                numero=fila.numero,
                cliente_tipo_documento=fila.cliente_tipo_documento,
                cliente_numero_documento=fila.cliente_numero_documento,
                importe_total=fila.importe_total,
                total_gravado=fila.total_gravado,
                total_exonerado=fila.total_exonerado,
                total_inafecto=fila.total_inafecto,
                total_exportacion=fila.total_exportacion,
                total_gratuito=fila.total_gratuito,
                total_igv=fila.total_igv,
                tasa_igv=_tasa_con_que_se_emitio(fila, negocio),
            )
            for fila in boletas
        ],
    )
    respuesta = enviar_resumen_diario(resumen, negocio, sesion)
    respuesta["fecha"] = jornada.isoformat()
    respuesta["informadas"] = len(boletas)
    return respuesta


@router.post("/resumen")
def enviar_resumen_diario(resumen: ResumenDiario, negocio: NegocioActual, sesion: Sesion) -> dict:
    """Envía el resumen diario de boletas y devuelve el ticket.

    El emisor del resumen se reemplaza por el del negocio autenticado: un
    negocio no puede resumir las boletas de otro.

    El ticket queda anotado en las boletas informadas. Todavía no cuentan
    como informadas —para eso hay que consultar el ticket—, pero sí dejan
    de aparecer como "sin enviar": ya viajaron.
    """
    certificado = certificado_de(negocio)
    credenciales, url = conexion(negocio)

    # El correlativo lo pone MINAT, igual que el número de la boleta. Si lo
    # eligiera quien llama, dos resúmenes del mismo día podrían salir con el
    # mismo identificador; probando contra beta pasó exactamente eso.
    try:
        registro = registrar_envio(
            sesion,
            negocio,
            generacion=resumen.fecha_generacion,
            referencia=resumen.fecha_emision,
            comprobantes=len(resumen.lineas),
        )
    except ErrorDeResumen as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

    resumen = resumen.model_copy(
        update={"emisor": negocio.como_emisor(), "correlativo": registro.correlativo}
    )

    archivo = resumen.nombre_archivo
    paquete = empaquetar(archivo, firmar_xml(generar_resumen_xml(resumen), certificado))
    try:
        ticket = cliente_para(credenciales, url).enviar_resumen(nombre_zip(archivo), paquete)
    except RechazoSunat as rechazo:
        # El correlativo queda gastado a propósito: un hueco en la
        # numeración de resúmenes es preferible a un identificador repetido.
        registro.estado = "rechazado"
        registro.codigo_sunat = rechazo.codigo
        registro.descripcion_sunat = rechazo.mensaje[:500]
        sesion.commit()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"codigo": rechazo.codigo, "mensaje": rechazo.mensaje},
        ) from rechazo
    except ErrorDeEnvio as error:
        registro.estado = "no_enviado"
        sesion.commit()
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    anotar_ticket(sesion, registro, ticket)
    marcadas = marcar_en_ticket(sesion, negocio, resumen, ticket)
    sesion.commit()

    return {
        "ticket": ticket,
        "resumen": resumen.identificador,
        "archivo": archivo,
        "comprobantes": len(resumen.lineas),
        "boletas_marcadas": marcadas,
        "ambiente": settings.SUNAT_ENV,
        "siguiente_paso": f"GET /api/v1/tributacion/ticket/{ticket}",
    }


@router.get("/ticket/{ticket}")
def consultar_ticket(ticket: str, negocio: NegocioActual, sesion: Sesion) -> dict:
    """Consulta un envío asíncrono y devuelve la constancia si ya está lista.

    Aquí se cierra el ciclo del resumen diario: si SUNAT lo aceptó, las
    boletas quedan informadas; si lo rechazó, vuelven a la bandeja.

    Solo se consulta un ticket de un resumen que este negocio envió, y la
    constancia tiene que nombrar ese resumen y este RUC. Si no, no se toca
    nada: dar por informadas unas boletas con la constancia de otro resumen
    es justo lo que la bandeja existe para evitar.
    """
    enviado = resumen_del_ticket(sesion, negocio, ticket)
    if enviado is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El ticket {ticket} no es de un resumen que haya enviado este negocio.",
        )
    credenciales, url = conexion(negocio)
    try:
        respuesta = cliente_para(credenciales, url).consultar_ticket(ticket)
    except RechazoSunat as rechazo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail={"codigo": rechazo.codigo, "mensaje": rechazo.mensaje},
        ) from rechazo
    except ErrorDeEnvio as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    if not respuesta.listo:
        return {"ticket": ticket, "estado": "en_proceso", "listo": False}

    try:
        nombre_cdr, cdr = extraer_xml(respuesta.contenido_zip)
        constancia = leer_cdr(cdr)
    except (ErrorDeEmpaquetado, ErrorDeCDR) as error:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"SUNAT devolvió una constancia que no se puede leer ({error}). "
            "Las boletas siguen esperando: vuelve a consultar el ticket.",
        ) from error
    motivo = discrepancia_de_resumen(
        constancia, ruc=negocio.ruc, identificador=enviado.identificador
    )
    if motivo:
        registro.error("La constancia del ticket %s %s", ticket, motivo)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=(
                f"La constancia que devolvió SUNAT no es del resumen {enviado.identificador}: "
                f"{motivo}. Las boletas siguen esperando: vuelve a consultar el ticket."
            ),
        )
    destino = guardar_cdr(f"R-{ticket}.zip", respuesta.contenido_zip, negocio)

    if constancia.aceptado:
        afectadas = confirmar_resumen(sesion, negocio, ticket, enviado.identificador)
    else:
        afectadas = liberar_ticket(sesion, negocio, ticket)
    cerrar_resumen(
        sesion,
        negocio,
        ticket,
        aceptado=constancia.aceptado,
        codigo=constancia.codigo,
        descripcion=constancia.descripcion,
    )
    sesion.commit()

    return {
        "ticket": ticket,
        "listo": True,
        "boletas_afectadas": afectadas,
        "estado": constancia.estado.value,
        "aceptado": constancia.aceptado,
        "codigo": constancia.codigo,
        "descripcion": constancia.descripcion,
        "observaciones": [
            {"codigo": o.codigo, "descripcion": o.descripcion} for o in constancia.observaciones
        ],
        "cdr": {"archivo": nombre_cdr, "guardado_en": str(destino)},
    }
