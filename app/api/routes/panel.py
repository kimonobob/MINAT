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
from app.negocios.consultas import (
    alertas_de,
    buscar_comprobante,
    listar_comprobantes,
    resumen_del_dia,
)
from app.tributacion.domain.tiempo import fecha_emision_peru

router = APIRouter(prefix="/panel", tags=["Panel"])


@router.get("/hoy")
def como_va_el_dia(
    negocio: NegocioActual,
    sesion: Sesion,
    dia: Annotated[date | None, Query(description="Por defecto, hoy")] = None,
) -> dict:
    """Cuánto se emitió, cuánto se facturó y qué falló."""
    return resumen_del_dia(sesion, negocio, dia)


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
    """Un comprobante con lo que respondió SUNAT."""
    fila = buscar_comprobante(sesion, negocio, serie, numero)
    if fila is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{negocio.razon_social} no tiene el comprobante {serie}-{numero}",
        )
    return fila.como_dict()


@router.get("/alertas")
def alertas(
    negocio: NegocioActual,
    sesion: Sesion,
    dia: date | None = None,
) -> dict:
    """Lo que requiere acción, de lo más grave a lo menos."""
    encontradas = alertas_de(sesion, negocio, dia or fecha_emision_peru())
    return {
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.razon_social},
        "cantidad": len(encontradas),
        "alertas": [alerta.como_dict() for alerta in encontradas],
    }
