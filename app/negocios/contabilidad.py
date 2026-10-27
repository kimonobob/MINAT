"""Los números del negocio, como los mira un contador.

MINAT ya guarda cada comprobante emitido; esto los suma para responder las
preguntas que de verdad se hacen a fin de mes: cuánto se vendió, cuál es la
base imponible, cuánto IGV hay que pagar, y cómo va contra el período
anterior.

Tres decisiones que hacen que las cifras sean CORRECTAS y no solo bonitas:

1. **Las notas de crédito restan.** Una NC (tipo 07) anula o descuenta una
   venta. Sumarla como una venta más inflaría los ingresos y el IGV: el
   error clásico. Acá entra con signo negativo.
2. **Lo rechazado por SUNAT no es venta.** Un comprobante rechazado no
   existe para efectos tributarios; se cuenta aparte, como problema a
   resolver, no como ingreso.
3. **"Ventas" no es "ganancia".** Esto suma lo FACTURADO. La ganancia real
   necesita los gastos, que MINAT no conoce. Se nombran las cosas por lo que
   son -ventas, base imponible, IGV- para no prometer lo que no se sabe.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import fecha_emision_peru

# Tipos que suman ventas y el que resta.
NOTA_CREDITO = "07"
FACTURA = "01"
BOLETA = "03"


@dataclass(frozen=True)
class Periodo:
    """Un rango de fechas y su equivalente anterior, para comparar."""

    clave: str
    etiqueta: str
    desde: date
    hasta: date
    previo_desde: date
    previo_hasta: date


def rango(clave: str, hoy: date | None = None) -> Periodo:
    """El rango del período pedido y el anterior comparable.

    El período anterior es del MISMO largo y pegado al actual: comparar un
    mes contra una semana no dice nada.
    """
    dia = hoy or fecha_emision_peru()
    clave = (clave or "mes").lower()

    if clave == "hoy":
        desde = hasta = dia
        etiqueta = "Hoy"
    elif clave == "semana":
        desde = dia - timedelta(days=6)
        hasta = dia
        etiqueta = "Últimos 7 días"
    elif clave == "anio":
        desde = date(dia.year, 1, 1)
        hasta = dia
        etiqueta = f"Año {dia.year}"
    else:  # mes
        clave = "mes"
        desde = date(dia.year, dia.month, 1)
        hasta = dia
        etiqueta = "Este mes"

    largo = (hasta - desde).days + 1
    previo_hasta = desde - timedelta(days=1)
    previo_desde = previo_hasta - timedelta(days=largo - 1)
    return Periodo(clave, etiqueta, desde, hasta, previo_desde, previo_hasta)


def _signo():
    """+1 para ventas, -1 para notas de crédito (que descuentan)."""
    return case((ComprobanteEmitido.tipo == NOTA_CREDITO, -1), else_=1)


def _base(negocio_ids: list[int] | None, desde: date, hasta: date):
    """Filtro común: rango de fechas, negocios en alcance y sin rechazados."""
    filtros = [
        ComprobanteEmitido.fecha_emision >= desde,
        ComprobanteEmitido.fecha_emision <= hasta,
        # Lo rechazado por SUNAT no cuenta como venta.
        ComprobanteEmitido.estado.notlike("rechaz%"),
    ]
    if negocio_ids is not None:
        filtros.append(ComprobanteEmitido.negocio_id.in_(negocio_ids))
    return filtros


def _dec(valor) -> Decimal:
    return Decimal(str(valor or 0)).quantize(Decimal("0.01"))


def totales(sesion: Session, negocio_ids: list[int] | None, desde: date, hasta: date) -> dict:
    """Las cifras del período: ventas, base imponible, IGV y cuántos documentos."""
    signo = _signo()
    fila = sesion.execute(
        select(
            func.coalesce(func.sum(ComprobanteEmitido.importe_total * signo), 0),
            func.coalesce(func.sum(ComprobanteEmitido.total_gravado * signo), 0),
            func.coalesce(func.sum(ComprobanteEmitido.total_igv * signo), 0),
            func.count(ComprobanteEmitido.id),
        ).where(*_base(negocio_ids, desde, hasta))
    ).one()
    ventas, base, igv, cantidad = _dec(fila[0]), _dec(fila[1]), _dec(fila[2]), int(fila[3] or 0)

    # Documentos que sí son venta (sin contar las notas de crédito), para
    # que el ticket promedio no salga distorsionado.
    ventas_doc = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                *_base(negocio_ids, desde, hasta), ComprobanteEmitido.tipo != NOTA_CREDITO
            )
        )
        or 0
    )
    promedio = _dec(ventas / ventas_doc) if ventas_doc else Decimal("0.00")

    return {
        "ventas": f"{ventas:.2f}",
        "base_imponible": f"{base:.2f}",
        "igv": f"{igv:.2f}",
        "comprobantes": cantidad,
        "ticket_promedio": f"{promedio:.2f}",
    }


def serie_diaria(
    sesion: Session, negocio_ids: list[int] | None, desde: date, hasta: date
) -> list[dict]:
    """Ventas por día, con los días en cero incluidos.

    Los ceros importan: un hueco en el gráfico es un día sin ventas, y
    saltárselo haría creer que el mes fue mejor de lo que fue.
    """
    signo = _signo()
    filas = sesion.execute(
        select(
            ComprobanteEmitido.fecha_emision,
            func.coalesce(func.sum(ComprobanteEmitido.importe_total * signo), 0),
            func.count(ComprobanteEmitido.id),
        )
        .where(*_base(negocio_ids, desde, hasta))
        .group_by(ComprobanteEmitido.fecha_emision)
    ).all()
    por_dia = {f[0]: (_dec(f[1]), int(f[2] or 0)) for f in filas}

    salida = []
    dia = desde
    while dia <= hasta:
        monto, cuantos = por_dia.get(dia, (Decimal("0.00"), 0))
        salida.append({"fecha": dia.isoformat(), "ventas": f"{monto:.2f}", "comprobantes": cuantos})
        dia += timedelta(days=1)
    return salida


def por_tipo(
    sesion: Session, negocio_ids: list[int] | None, desde: date, hasta: date
) -> list[dict]:
    """Cuánto vino de boletas y cuánto de facturas (y cuánto se anuló)."""
    etiquetas = {FACTURA: "Facturas", BOLETA: "Boletas", NOTA_CREDITO: "Notas de crédito"}
    filas = sesion.execute(
        select(
            ComprobanteEmitido.tipo,
            func.coalesce(func.sum(ComprobanteEmitido.importe_total), 0),
            func.count(ComprobanteEmitido.id),
        )
        .where(*_base(negocio_ids, desde, hasta))
        .group_by(ComprobanteEmitido.tipo)
    ).all()
    return [
        {
            "tipo": f[0],
            "etiqueta": etiquetas.get(f[0], f[0]),
            "monto": f"{_dec(f[1]):.2f}",
            "cantidad": int(f[2] or 0),
        }
        for f in sorted(filas, key=lambda x: x[0])
    ]


def por_negocio(
    sesion: Session, negocio_ids: list[int] | None, desde: date, hasta: date
) -> list[dict]:
    """Ventas de cada negocio, de mayor a menor. Solo tiene sentido para MINAT."""
    signo = _signo()
    filas = sesion.execute(
        select(
            Negocio.ruc,
            Negocio.razon_social,
            Negocio.nombre_comercial,
            func.coalesce(func.sum(ComprobanteEmitido.importe_total * signo), 0),
            func.count(ComprobanteEmitido.id),
        )
        .join(ComprobanteEmitido, ComprobanteEmitido.negocio_id == Negocio.id)
        .where(*_base(negocio_ids, desde, hasta))
        .group_by(Negocio.id)
    ).all()
    salida = [
        {
            "ruc": f[0],
            "nombre": f[2] or f[1],
            "ventas": f"{_dec(f[3]):.2f}",
            "comprobantes": int(f[4] or 0),
        }
        for f in filas
    ]
    return sorted(salida, key=lambda x: Decimal(x["ventas"]), reverse=True)


def problemas(sesion: Session, negocio_ids: list[int] | None, desde: date, hasta: date) -> dict:
    """Lo que NO salió bien: rechazados y pendientes de envío.

    Va aparte de las ventas a propósito: son plata que el negocio cree tener
    y SUNAT no reconoce. Es lo primero que un contador quiere ver.
    """
    filtros = [
        ComprobanteEmitido.fecha_emision >= desde,
        ComprobanteEmitido.fecha_emision <= hasta,
    ]
    if negocio_ids is not None:
        filtros.append(ComprobanteEmitido.negocio_id.in_(negocio_ids))

    rechazados = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                *filtros, ComprobanteEmitido.estado.like("rechaz%")
            )
        )
        or 0
    )
    aceptados = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                *filtros, ComprobanteEmitido.estado.like("aceptado%")
            )
        )
        or 0
    )
    total = sesion.scalar(select(func.count(ComprobanteEmitido.id)).where(*filtros)) or 0
    return {
        "rechazados": int(rechazados),
        "aceptados": int(aceptados),
        "sin_confirmar": int(total - rechazados - aceptados),
        "total": int(total),
    }


def _variacion(actual: str, previo: str) -> dict | None:
    """Cuánto cambió contra el período anterior, en % y en soles.

    Devuelve None cuando antes no hubo nada: un "+∞%" no informa, y decir
    "subió 100%" desde cero es mentira estadística.
    """
    a, p = Decimal(actual), Decimal(previo)
    if p == 0:
        return None
    pct = (a - p) / p * 100
    return {
        "porcentaje": f"{pct:.1f}",
        "sube": pct >= 0,
        "diferencia": f"{(a - p):.2f}",
    }


def tablero(
    sesion: Session,
    negocio_ids: list[int] | None,
    clave_periodo: str = "mes",
    hoy: date | None = None,
    con_negocios: bool = False,
) -> dict:
    """Todo el tablero de un tirón: cifras, comparativa, serie y desgloses."""
    p = rango(clave_periodo, hoy)
    actual = totales(sesion, negocio_ids, p.desde, p.hasta)
    previo = totales(sesion, negocio_ids, p.previo_desde, p.previo_hasta)

    tablero_datos = {
        "periodo": {
            "clave": p.clave,
            "etiqueta": p.etiqueta,
            "desde": p.desde.isoformat(),
            "hasta": p.hasta.isoformat(),
        },
        "totales": actual,
        "previo": previo,
        "variacion": {
            "ventas": _variacion(actual["ventas"], previo["ventas"]),
            "igv": _variacion(actual["igv"], previo["igv"]),
        },
        "serie": serie_diaria(sesion, negocio_ids, p.desde, p.hasta),
        "por_tipo": por_tipo(sesion, negocio_ids, p.desde, p.hasta),
        "problemas": problemas(sesion, negocio_ids, p.desde, p.hasta),
    }
    if con_negocios:
        tablero_datos["por_negocio"] = por_negocio(sesion, negocio_ids, p.desde, p.hasta)
    return tablero_datos


__all__ = [
    "Periodo",
    "por_negocio",
    "por_tipo",
    "problemas",
    "rango",
    "serie_diaria",
    "tablero",
    "totales",
]
