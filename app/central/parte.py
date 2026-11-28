"""El parte que cada instalación manda al central.

La regla para decidir si un dato entra acá es una sola: **¿sirve para
atender al local sin tener que llamarlo por teléfono?** Si la respuesta es
no, no entra. Los comprobantes, los clientes y el certificado se quedan en
la máquina del negocio.

Lo que sí sirve, y por qué:

- **cómo va el día**: para saber si el local está trabajando o si dejó de
  emitir a media tarde, que es la señal de que algo se rompió.
- **alertas**: las mismas que ve el dueño en su panel. Si nadie las mira
  allá, alguien tiene que verlas acá.
- **certificado**: vence, y vencer un domingo deja al local sin poder
  emitir el lunes. Con 20 clientes esto se olvida solo.
- **cola**: lo que se emitió y no llegó a SUNAT. Es reparable, pero alguien
  tiene que enterarse.
- **versión y ambiente**: con 20 instalaciones, saber cuál quedó vieja o
  cuál sigue apuntando a beta deja de ser un detalle.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import respaldo
from app.core.config import settings
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.consultas import alertas_de, resumen_del_dia, vigencia_certificado
from app.negocios.modelos import Negocio
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.cdr import EstadoComprobante


def armar_parte(sesion: Session, dia: date | None = None) -> dict:
    """El estado de esta instalación, listo para viajar.

    Una instalación atiende normalmente a un negocio —el local donde está—
    pero se arma como lista por si alguien corre dos en la misma máquina.
    """
    jornada = dia or fecha_emision_peru()
    negocios = list(sesion.scalars(select(Negocio).order_by(Negocio.id)))
    return {
        "version": settings.APP_VERSION,
        "ambiente": settings.SUNAT_ENV,
        "fecha": jornada.isoformat(),
        "respaldo_configurado": bool(settings.MINAT_RESPALDO_RUTA),
        # Cuándo se fotografió la base por última vez, y si está fallando:
        # un local que dejó de respaldar no se entera solo.
        "respaldo": respaldo.estado(),
        "negocios": [_parte_de(sesion, negocio, jornada) for negocio in negocios],
    }


def _parte_de(sesion: Session, negocio: Negocio, jornada: date) -> dict:
    dia = resumen_del_dia(sesion, negocio, jornada)
    alertas = alertas_de(sesion, negocio, jornada)
    return {
        "ruc": negocio.ruc,
        "nombre": negocio.razon_social,
        "nombre_comercial": negocio.nombre_comercial,
        "tasa_igv": f"{negocio.tasa_igv:.2f}",
        "activo": negocio.activo,
        "emitidos_hoy": dia["emitidos"],
        "facturado_hoy": dia["facturado"],
        "requieren_accion": dia["requieren_accion"],
        "certificado": vigencia_certificado(negocio, jornada),
        "pendientes_de_envio": _pendientes_de_envio(sesion, negocio),
        "boletas_sin_informar": _boletas_sin_informar(sesion, negocio, jornada),
        "ultima_emision": _ultima_emision(sesion, negocio),
        "alertas": {
            "total": len(alertas),
            "criticas": sum(1 for a in alertas if a.severidad.value == "critica"),
            # Solo las tres peores: el parte es un resumen, no un registro.
            "principales": [
                {"tipo": a.tipo, "severidad": a.severidad.value, "titulo": a.titulo}
                for a in alertas[:3]
            ],
        },
    }


def _pendientes_de_envio(sesion: Session, negocio: Negocio) -> int:
    """Comprobantes emitidos que SUNAT todavía no recibió."""
    return (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                ComprobanteEmitido.negocio_id == negocio.id,
                ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
            )
        )
        or 0
    )


def _boletas_sin_informar(sesion: Session, negocio: Negocio, hoy: date) -> int:
    """Boletas de días anteriores que no viajaron en ningún resumen.

    Las de hoy no cuentan: todavía están en plazo y se informan al cerrar.
    """
    return (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                ComprobanteEmitido.negocio_id == negocio.id,
                ComprobanteEmitido.tipo == TipoComprobante.BOLETA.value,
                ComprobanteEmitido.fecha_emision < hoy,
                ComprobanteEmitido.resumen_ticket.is_(None),
                ComprobanteEmitido.resumen_diario.is_(None),
                ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
            )
        )
        or 0
    )


def _ultima_emision(sesion: Session, negocio: Negocio) -> str | None:
    """Cuándo emitió por última vez.

    Es el dato que más rápido dice "este local dejó de trabajar": un restaurante
    que no emite desde las 13:00 un sábado tiene algo roto.
    """
    fila = sesion.scalar(
        select(ComprobanteEmitido.emitido_en)
        .where(ComprobanteEmitido.negocio_id == negocio.id)
        .order_by(ComprobanteEmitido.emitido_en.desc())
        .limit(1)
    )
    return fila.isoformat() if fila else None


__all__ = ["armar_parte"]
