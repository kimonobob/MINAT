"""Lecturas para el panel: qué se emitió, cómo va el día y qué requiere acción.

Las alertas de aquí son **reglas**, no inferencia: deterministas, auditables
y baratas. Un modelo de lenguaje no aporta nada para saber que una factura
fue rechazada —eso es una comparación—; aporta más arriba, redactando el
aviso o priorizando la bandeja.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.cdr import EstadoComprobante

# El resumen diario se puede enviar hasta el séptimo día calendario. Se avisa
# antes para que quede margen de reacción.
DIAS_PLAZO_RESUMEN = 7
DIAS_AVISO_RESUMEN = 2
DIAS_AVISO_CERTIFICADO = 30


class Severidad(str, Enum):
    """Cuánto corre. Ordena la bandeja de trabajo."""

    CRITICA = "critica"
    ALTA = "alta"
    MEDIA = "media"


@dataclass(frozen=True)
class Alerta:
    """Algo que requiere acción, con qué hacer ya dicho."""

    tipo: str
    severidad: Severidad
    negocio_ruc: str
    negocio_nombre: str
    titulo: str
    detalle: str
    accion: str
    referencia: str | None = None

    def como_dict(self) -> dict:
        return {
            "tipo": self.tipo,
            "severidad": self.severidad.value,
            "negocio": {"ruc": self.negocio_ruc, "nombre": self.negocio_nombre},
            "titulo": self.titulo,
            "detalle": self.detalle,
            "accion": self.accion,
            "referencia": self.referencia,
        }


# --- consultas -------------------------------------------------------------


def listar_comprobantes(
    sesion: Session,
    negocio: Negocio,
    *,
    desde: date | None = None,
    hasta: date | None = None,
    estado: str | None = None,
    tipo: str | None = None,
    limite: int = 100,
    desplazamiento: int = 0,
) -> list[ComprobanteEmitido]:
    """Comprobantes del negocio, del más reciente al más antiguo."""
    consulta = select(ComprobanteEmitido).where(ComprobanteEmitido.negocio_id == negocio.id)
    if desde:
        consulta = consulta.where(ComprobanteEmitido.fecha_emision >= desde)
    if hasta:
        consulta = consulta.where(ComprobanteEmitido.fecha_emision <= hasta)
    if estado:
        consulta = consulta.where(ComprobanteEmitido.estado == estado)
    if tipo:
        consulta = consulta.where(ComprobanteEmitido.tipo == tipo)
    consulta = consulta.order_by(
        ComprobanteEmitido.fecha_emision.desc(), ComprobanteEmitido.id.desc()
    )
    return list(sesion.scalars(consulta.limit(min(limite, 500)).offset(desplazamiento)).all())


def buscar_comprobante(
    sesion: Session, negocio: Negocio, serie: str, numero: int
) -> ComprobanteEmitido | None:
    return sesion.scalar(
        select(ComprobanteEmitido).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.serie == serie.upper(),
            ComprobanteEmitido.numero == numero,
        )
    )


def resumen_del_dia(sesion: Session, negocio: Negocio, dia: date | None = None) -> dict:
    """Cómo va el día: cuánto se emitió, cuánto se facturó y qué falló."""
    jornada = dia or fecha_emision_peru()
    filas = sesion.execute(
        select(
            ComprobanteEmitido.estado,
            func.count(ComprobanteEmitido.id),
            func.coalesce(func.sum(ComprobanteEmitido.importe_total), 0),
        )
        .where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.fecha_emision == jornada,
        )
        .group_by(ComprobanteEmitido.estado)
    ).all()

    por_estado = {estado: {"cantidad": n, "importe": f"{Decimal(t):.2f}"} for estado, n, t in filas}
    emitidos = sum(d["cantidad"] for d in por_estado.values())
    facturado = sum(
        Decimal(d["importe"])
        for estado, d in por_estado.items()
        if estado != EstadoComprobante.RECHAZADO.value
    )
    return {
        "fecha": jornada.isoformat(),
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.razon_social},
        "emitidos": emitidos,
        "facturado": f"{facturado:.2f}",
        "por_estado": por_estado,
        "requieren_accion": por_estado.get(EstadoComprobante.RECHAZADO.value, {}).get("cantidad", 0)
        + por_estado.get(EstadoComprobante.PENDIENTE.value, {}).get("cantidad", 0),
    }


# --- alertas ---------------------------------------------------------------


def alertas_de(sesion: Session, negocio: Negocio, hoy: date | None = None) -> list[Alerta]:
    """Todo lo que requiere acción en este negocio, de lo más grave a lo menos."""
    jornada = hoy or fecha_emision_peru()
    encontradas: list[Alerta] = []
    encontradas += _boletas_sin_resumen(sesion, negocio, jornada)
    encontradas += _rechazados(sesion, negocio, jornada)
    encontradas += _pendientes(sesion, negocio, jornada)
    encontradas += _sin_actividad(sesion, negocio, jornada)
    orden = {Severidad.CRITICA: 0, Severidad.ALTA: 1, Severidad.MEDIA: 2}
    return sorted(encontradas, key=lambda a: orden[a.severidad])


def _boletas_sin_resumen(sesion: Session, negocio: Negocio, hoy: date) -> list[Alerta]:
    """La más grave: pasado el plazo es una infracción del cliente."""
    filas = sesion.execute(
        select(
            ComprobanteEmitido.fecha_emision,
            func.count(ComprobanteEmitido.id),
        )
        .where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.tipo == TipoComprobante.BOLETA.value,
            ComprobanteEmitido.resumen_diario.is_(None),
            ComprobanteEmitido.estado != EstadoComprobante.RECHAZADO.value,
            ComprobanteEmitido.fecha_emision < hoy,
        )
        .group_by(ComprobanteEmitido.fecha_emision)
    ).all()

    alertas = []
    for dia, cantidad in filas:
        vencimiento = dia + timedelta(days=DIAS_PLAZO_RESUMEN)
        restantes = (vencimiento - hoy).days
        severidad = Severidad.CRITICA if restantes <= DIAS_AVISO_RESUMEN else Severidad.ALTA
        if restantes < 0:
            detalle = (
                f"El plazo venció hace {abs(restantes)} día(s). "
                "Ya es una infracción del contribuyente."
            )
        else:
            detalle = f"Quedan {restantes} día(s) de plazo para informarlas."
        alertas.append(
            Alerta(
                tipo="resumen_sin_enviar",
                severidad=severidad,
                negocio_ruc=negocio.ruc,
                negocio_nombre=negocio.razon_social,
                titulo=f"{cantidad} boleta(s) del {dia.isoformat()} sin informar",
                detalle=detalle,
                accion="Enviar el resumen diario de ese día.",
                referencia=dia.isoformat(),
            )
        )
    return alertas


def _rechazados(sesion: Session, negocio: Negocio, hoy: date) -> list[Alerta]:
    rechazados = sesion.scalars(
        select(ComprobanteEmitido).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.estado == EstadoComprobante.RECHAZADO.value,
            ComprobanteEmitido.fecha_emision >= hoy - timedelta(days=30),
        )
    ).all()

    alertas = []
    for comprobante in rechazados:
        es_factura = comprobante.tipo == TipoComprobante.FACTURA.value
        accion = (
            "Corregir el dato y emitir un comprobante NUEVO: "
            f"el número {comprobante.numeracion} ya no se puede reutilizar."
            if es_factura
            else "Corregir el dato y volver a enviar con el mismo número."
        )
        alertas.append(
            Alerta(
                tipo="comprobante_rechazado",
                severidad=Severidad.ALTA,
                negocio_ruc=negocio.ruc,
                negocio_nombre=negocio.razon_social,
                titulo=f"SUNAT rechazó {comprobante.numeracion}",
                detalle=(
                    f"[{comprobante.codigo_sunat}] {comprobante.descripcion_sunat or ''}"
                ).strip(),
                accion=accion,
                referencia=comprobante.numeracion,
            )
        )
    return alertas


def _pendientes(sesion: Session, negocio: Negocio, hoy: date) -> list[Alerta]:
    """Se emitió pero el envío no se completó: SUNAT no lo tiene."""
    cantidad = sesion.scalar(
        select(func.count(ComprobanteEmitido.id)).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
        )
    )
    if not cantidad:
        return []
    return [
        Alerta(
            tipo="envio_incompleto",
            severidad=Severidad.CRITICA,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo=f"{cantidad} comprobante(s) emitido(s) sin llegar a SUNAT",
            detalle=(
                "Se entregaron al cliente y consumieron numeración, pero SUNAT "
                "no los tiene registrados."
            ),
            accion="Reintentar el envío.",
        )
    ]


def _sin_actividad(sesion: Session, negocio: Negocio, hoy: date) -> list[Alerta]:
    """Factura todos los días y hoy no emitió nada: algo puede estar caído."""
    emitidos_hoy = sesion.scalar(
        select(func.count(ComprobanteEmitido.id)).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.fecha_emision == hoy,
        )
    )
    if emitidos_hoy:
        return []
    dias_con_actividad = sesion.scalar(
        select(func.count(func.distinct(ComprobanteEmitido.fecha_emision))).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.fecha_emision >= hoy - timedelta(days=7),
        )
    )
    if not dias_con_actividad or dias_con_actividad < 3:
        return []
    return [
        Alerta(
            tipo="sin_actividad",
            severidad=Severidad.MEDIA,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo="Hoy no ha emitido ningún comprobante",
            detalle=f"Emitió en {dias_con_actividad} de los últimos 7 días.",
            accion="Confirmar con el negocio que su sistema está operativo.",
        )
    ]


def alertas_de_todos(sesion: Session, hoy: date | None = None) -> list[Alerta]:
    """Bandeja del panel maestro: todos los negocios activos."""
    negocios = sesion.scalars(select(Negocio).where(Negocio.activo.is_(True))).all()
    todas: list[Alerta] = []
    for negocio in negocios:
        todas += alertas_de(sesion, negocio, hoy)
    orden = {Severidad.CRITICA: 0, Severidad.ALTA: 1, Severidad.MEDIA: 2}
    return sorted(todas, key=lambda a: orden[a.severidad])


__all__ = [
    "DIAS_AVISO_CERTIFICADO",
    "DIAS_PLAZO_RESUMEN",
    "Alerta",
    "Severidad",
    "alertas_de",
    "alertas_de_todos",
    "buscar_comprobante",
    "listar_comprobantes",
    "resumen_del_dia",
]
