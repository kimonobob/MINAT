"""Lecturas del panel: lo emitido, cómo va el día y qué requiere acción.

Todo lo de aquí está acotado al negocio autenticado. Un negocio nunca ve
comprobantes de otro, ni siquiera por error de filtro: la consulta parte del
`negocio.id` que resolvió la llave.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.api.dependencias import NegocioActual, Sesion
from app.negocios.accesos import accesos_de
from app.negocios.consultas import (
    alertas_de,
    buscar_comprobante,
    listar_comprobantes,
    resumen_del_dia,
    series_de,
)
from app.negocios.identidad import ErrorDeConsulta
from app.negocios.identidad import consultar as identidad_de
from app.negocios.ticket import plantilla_de
from app.tributacion.domain.enums import Moneda, TipoDocumentoIdentidad
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.numero_letras import monto_en_letras
from app.tributacion.sunat.representacion import cadena_qr, qr_svg

router = APIRouter(prefix="/panel", tags=["Panel"])

# Lo que va impreso arriba del ticket. Son los nombres del catálogo 01.
DENOMINACIONES = {
    "01": "FACTURA ELECTRONICA",
    "03": "BOLETA DE VENTA ELECTRONICA",
}


@router.get("/hoy")
def como_va_el_dia(
    negocio: NegocioActual,
    sesion: Sesion,
    dia: Annotated[date | None, Query(description="Por defecto, hoy")] = None,
) -> dict:
    """Cuánto se emitió, cuánto se facturó y qué falló."""
    return resumen_del_dia(sesion, negocio, dia)


@router.get("/series")
def series(negocio: NegocioActual, sesion: Sesion) -> dict:
    """Los datos del emisor, su tasa de IGV y el número que sigue en cada serie.

    Lo consume la caja: necesita saber a nombre de quién imprime, con qué
    tasa cobra y qué folio le tocaría, sin tener que pedir un cálculo
    completo solo para leer un número.
    """
    return {
        "negocio": {
            "ruc": negocio.ruc,
            "razon_social": negocio.razon_social,
            "nombre_comercial": negocio.nombre_comercial,
            "direccion": negocio.direccion,
            "distrito": negocio.distrito,
            "provincia": negocio.provincia,
            "departamento": negocio.departamento,
            # Como texto, igual que en el XML: la caja la muestra y la manda
            # de vuelta, y un 8.0 en JSON es un float que no queremos que
            # nadie redondee por el camino.
            "tasa_igv": f"{negocio.tasa_igv:.2f}",
        },
        "series": series_de(sesion, negocio),
        # Cómo imprime este negocio. Va acá y no solo con cada ticket para
        # que la caja se vea como el papel real desde antes de emitir nada.
        "plantilla": plantilla_de(sesion, negocio).como_dict(),
    }


@router.get("/comprobantes")
def listar(
    negocio: NegocioActual,
    sesion: Sesion,
    desde: date | None = None,
    hasta: date | None = None,
    estado: Annotated[
        str | None,
        Query(description="aceptado, aceptado_con_observaciones, rechazado o pendiente"),
    ] = None,
    tipo: Annotated[str | None, Query(description="01 factura, 03 boleta")] = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
    desplazamiento: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Comprobantes del negocio, del más reciente al más antiguo."""
    filas = listar_comprobantes(
        sesion,
        negocio,
        desde=desde,
        hasta=hasta,
        estado=estado,
        tipo=tipo,
        limite=limite,
        desplazamiento=desplazamiento,
    )
    return {
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.razon_social},
        "cantidad": len(filas),
        "comprobantes": [fila.como_dict() for fila in filas],
    }


@router.get("/comprobantes/{serie}-{numero}")
def detalle(serie: str, numero: int, negocio: NegocioActual, sesion: Sesion) -> dict:
    """Un comprobante con lo que respondió SUNAT, y cómo llegó a ese estado."""
    from app.negocios.comprobantes import historial_de

    fila = buscar_comprobante(sesion, negocio, serie, numero)
    if fila is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{negocio.razon_social} no tiene el comprobante {serie}-{numero}",
        )
    return {**fila.como_dict(), "historial": historial_de(sesion, fila)}


@router.get("/comprobantes/{serie}-{numero}/ticket")
def ticket(serie: str, numero: int, negocio: NegocioActual, sesion: Sesion) -> dict:
    """Todo lo que necesita el papel que se le entrega al cliente.

    El comprobante electrónico es el XML; esto es su representación
    impresa. Trae dos cosas que no están en el detalle normal porque solo
    el papel las exige: el valor resumen y el código QR (RS 113-2018,
    anexo 6.2 y 6.4).
    """
    fila = buscar_comprobante(sesion, negocio, serie, numero)
    if fila is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{negocio.razon_social} no tiene el comprobante {serie}-{numero}",
        )

    cadena = ""
    svg = ""
    if fila.hash_firma:
        cadena = cadena_qr(
            ruc_emisor=negocio.ruc,
            tipo_comprobante=fila.tipo,
            serie=fila.serie,
            numero=fila.numero,
            total_igv=fila.total_igv,
            importe_total=fila.importe_total,
            fecha_emision=fila.fecha_emision,
            tipo_documento_cliente=fila.cliente_tipo_documento,
            numero_documento_cliente=fila.cliente_numero_documento,
            valor_resumen=fila.hash_firma,
        )
        svg = qr_svg(cadena)

    return {
        "emisor": {
            "ruc": negocio.ruc,
            "razon_social": negocio.razon_social,
            "nombre_comercial": negocio.nombre_comercial,
            "direccion": negocio.direccion,
            "distrito": negocio.distrito,
            "provincia": negocio.provincia,
            "departamento": negocio.departamento,
        },
        "comprobante": fila.como_dict(),
        "denominacion": DENOMINACIONES.get(fila.tipo, "COMPROBANTE ELECTRONICO"),
        "leyenda": monto_en_letras(fila.importe_total, Moneda(fila.moneda)),
        # Sin firma no hay valor resumen, y sin valor resumen el QR estaría
        # incompleto. Antes que imprimir un QR inválido, no se imprime.
        "qr": {"cadena": cadena, "svg": svg},
        # Lo que el negocio puso de su parte: su logo, su teléfono, su
        # despedida y el ancho de su rollo. Viaja con el ticket para que
        # cualquier caja —la de MINAT o la de un sistema propio— imprima
        # igual sin tener que pedirlo aparte.
        "plantilla": plantilla_de(sesion, negocio).como_dict(),
    }


@router.get("/identidad/{tipo_documento}/{numero}")
def identidad(
    tipo_documento: str,
    numero: str,
    negocio: NegocioActual,
    sesion: Sesion,
) -> dict:
    """A nombre de quién emitir: el nombre que corresponde a ese documento.

    Lo consume la caja mientras el cajero teclea el DNI o el RUC, para que
    no tenga que escribir el nombre con la cola esperando — y para que no
    lo escriba mal, que después solo se corrige con una nota de crédito.

    **Responde 200 aunque no encuentre nada.** No es descuido: una caja que
    no puede cobrar porque un servicio de terceros está caído es peor que
    una caja sin esta comodidad. Cuando falla se dice por qué y el nombre se
    escribe a mano, como siempre.

    La consulta sale del servidor y no del navegador a propósito: el token
    del proveedor no baja nunca al equipo del local.
    """
    try:
        tipo = TipoDocumentoIdentidad(tipo_documento)
    except ValueError:
        return {
            "encontrado": False,
            "tipo_documento": tipo_documento,
            "numero": numero,
            "motivo": "Ese tipo de documento no existe en el catálogo de SUNAT.",
        }

    try:
        return identidad_de(sesion, tipo, numero).como_dict()
    except ErrorDeConsulta as error:
        return {
            "encontrado": False,
            "tipo_documento": tipo.value,
            "numero": numero,
            "motivo": str(error),
        }


@router.get("/accesos")
def accesos(
    negocio: NegocioActual,
    sesion: Sesion,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict:
    """Quién entró a los datos de este negocio desde fuera, y qué hizo.

    Es la contrapartida de que los comprobantes vivan en un servidor que el
    negocio no administra: puede ver, cuando quiera y sin pedir permiso,
    cada vez que soporte abrió su ficha, le cambió la tasa o le rotó la
    llave.

    Solo aparece el acceso de terceros. Lo que hace el propio negocio con lo
    suyo —emitir, consultar, cerrar el día— no es un acceso: es su trabajo,
    y ya está en sus comprobantes.
    """
    filas = accesos_de(sesion, negocio, limite=limite)
    return {
        "cantidad": len(filas),
        "accesos": [acceso.como_dict() for acceso in filas],
        "nota": (
            "Cada vez que soporte abre los datos de tu negocio queda anotado acá. "
            "Si ves algo que no reconoces, avísanos."
        ),
    }


@router.get("/alertas")
def alertas(
    negocio: NegocioActual,
    sesion: Sesion,
    dia: date | None = None,
) -> dict:
    """Lo que requiere acción, de lo más grave a lo menos.

    Sin las notas del operador de MINAT: el dueño ve la alerta entera —es su
    obligación y tiene que verla— pero a quién se le asignó y por qué se
    pospuso es de la casa, no del cliente.
    """
    encontradas = alertas_de(sesion, negocio, dia or fecha_emision_peru())
    return {
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.razon_social},
        "cantidad": len(encontradas),
        "alertas": [alerta.como_dict(con_atencion=False) for alerta in encontradas],
    }
