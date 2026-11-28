"""Lecturas para el panel: qué se emitió, cómo va el día y qué requiere acción.

Las alertas de aquí son **reglas**, no inferencia: deterministas, auditables
y baratas. Un modelo de lenguaje no aporta nada para saber que una factura
fue rechazada —eso es una comparación—; aporta más arriba, redactando el
aviso o priorizando la bandeja.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import licencia as _licencia
from app.core import respaldo
from app.core.config import settings
from app.core.secretos import ErrorDeSecreto
from app.negocios import atencion, interfaces
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.modelos import Negocio, Serie
from app.negocios.resumenes import ResumenEnviado
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.cdr import EstadoComprobante, es_de_credenciales, requiere_revision
from app.tributacion.sunat.firma import CertificadoDigital, ErrorDeFirma

# El resumen diario se puede enviar hasta el séptimo día calendario. Se avisa
# antes para que quede margen de reacción.
DIAS_PLAZO_RESUMEN = 7
DIAS_AVISO_RESUMEN = 2
DIAS_AVISO_CERTIFICADO = 30
# La licencia se renueva con un código, no con un trámite: una semana alcanza.
DIAS_AVISO_LICENCIA = 7
# Cuántos días antes de un cambio de tasa programado se avisa.
DIAS_AVISO_TASA = 7

# La factura, y la nota que la corrige, tienen tres días calendario contados
# desde el siguiente a su emisión (R.S. 000003-2023/SUNAT). Pasado eso, lo no
# enviado ya no tiene calidad de factura electrónica aunque el cliente la
# tenga en la mano.
DIAS_PLAZO_FACTURA = 3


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

    # Para las que corren contra un plazo: cuánto falta (negativo si ya
    # venció) y de cuántos días era. La consola dibuja con eso la barra.
    dias_restantes: int | None = None
    plazo_dias: int | None = None

    # Lo que alguien anotó sobre ella: quién se ocupa, hasta cuándo se
    # pospuso. Viaja pegada a la alerta y no dentro, porque la alerta la
    # produce una regla y la anotación la produce una persona.
    atencion: dict | None = None

    @property
    def clave(self) -> str:
        """Lo que identifica a esta alerta entre una evaluación y la siguiente.

        Las alertas no se guardan: se recalculan cada vez. Para que «el
        resumen del 20 de agosto de este negocio» siga siendo la misma
        alerta mañana hace falta un nombre estable, y ese nombre es el tipo
        más aquello sobre lo que trata.
        """
        return f"{self.tipo}:{self.referencia or ''}"

    @property
    def silenciada(self) -> bool:
        return bool(self.atencion and self.atencion.get("silenciada"))

    def como_dict(self, con_atencion: bool = True) -> dict:
        """La alerta como la ve quien la pide.

        `con_atencion=False` deja fuera lo que anotó el operador de MINAT.
        El dueño del negocio tiene que ver la alerta —es su obligación
        tributaria— pero no las notas internas de quien la atiende.
        """
        return {
            "tipo": self.tipo,
            "clave": self.clave,
            "severidad": self.severidad.value,
            "negocio": {"ruc": self.negocio_ruc, "nombre": self.negocio_nombre},
            "titulo": self.titulo,
            "detalle": self.detalle,
            "accion": self.accion,
            "referencia": self.referencia,
            "dias_restantes": self.dias_restantes,
            "plazo_dias": self.plazo_dias,
            "atencion": self.atencion if con_atencion else None,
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


def comprobante_con_referencia(
    sesion: Session, negocio: Negocio, referencia: str
) -> ComprobanteEmitido | None:
    """El comprobante que ya se emitió para esa venta del sistema de origen."""
    return sesion.scalar(
        select(ComprobanteEmitido).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.referencia_externa == referencia,
        )
    )


def boletas_por_informar(sesion: Session, negocio: Negocio, dia: date) -> list[ComprobanteEmitido]:
    """Las boletas de ese día que SUNAT todavía no tiene.

    La norma pide el resumen diario "salvo que opte por enviar, en lugar de
    ese resumen, un ejemplar de la boleta" (RS 114-2019, num. 7.3 de la RS
    097-2012). MINAT manda cada boleta sola; el resumen queda para las que
    no llegaron (pendientes). Las aceptadas ya están informadas y las
    rechazadas nunca existieron. Las que ya llevan ticket, tampoco: volver a
    informarlas duplicaría la venta ante SUNAT (auditoría, AUD-03).
    """
    return list(
        sesion.scalars(
            select(ComprobanteEmitido)
            .where(
                ComprobanteEmitido.negocio_id == negocio.id,
                ComprobanteEmitido.tipo == TipoComprobante.BOLETA.value,
                ComprobanteEmitido.fecha_emision == dia,
                ComprobanteEmitido.resumen_ticket.is_(None),
                ComprobanteEmitido.resumen_diario.is_(None),
                ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
            )
            .order_by(ComprobanteEmitido.numero)
        )
    )


def nota_que_anula(sesion: Session, negocio: Negocio, afectado: str) -> ComprobanteEmitido | None:
    """La nota de crédito que ya anuló ese comprobante, si existe.

    Sirve para lo obvio y para lo que no lo es tanto: impedir que una misma
    boleta se anule dos veces. Dos notas sobre el mismo documento no las
    rechaza SUNAT —son válidas para casos distintos— pero en un restaurante
    casi siempre significan que alguien apretó dos veces.
    """
    return sesion.scalar(
        select(ComprobanteEmitido)
        .where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.afecta_a == afectado,
            ComprobanteEmitido.estado != EstadoComprobante.RECHAZADO.value,
        )
        .limit(1)
    )


def resumen_del_dia(sesion: Session, negocio: Negocio, dia: date | None = None) -> dict:
    """Cómo va el día: cuánto se emitió, cuánto se facturó y qué falló.

    Lo facturado es **neto**: las notas de crédito se restan. Sumarlas —que
    es lo que salía antes de que existieran— hacía que anular una boleta de
    S/46 subiera la venta del día en S/46 en vez de bajarla. El dueño mira
    ese número para saber cuánto entró; tiene que ser el que entró.
    """
    jornada = dia or fecha_emision_peru()
    filas = sesion.execute(
        select(
            ComprobanteEmitido.estado,
            ComprobanteEmitido.tipo,
            func.count(ComprobanteEmitido.id),
            func.coalesce(func.sum(ComprobanteEmitido.importe_total), 0),
        )
        .where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.fecha_emision == jornada,
        )
        .group_by(ComprobanteEmitido.estado, ComprobanteEmitido.tipo)
    ).all()

    por_estado: dict[str, dict] = {}
    facturado = Decimal("0")
    anulado = Decimal("0")
    notas = 0
    for estado, tipo, cantidad, total in filas:
        acumulado = por_estado.setdefault(estado, {"cantidad": 0, "importe": Decimal("0")})
        acumulado["cantidad"] += cantidad
        acumulado["importe"] += Decimal(total)
        if estado == EstadoComprobante.RECHAZADO.value:
            continue
        if tipo == TipoComprobante.NOTA_CREDITO.value:
            anulado += Decimal(total)
            notas += cantidad
        else:
            facturado += Decimal(total)

    return {
        "fecha": jornada.isoformat(),
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.razon_social},
        "emitidos": sum(d["cantidad"] for d in por_estado.values()),
        "facturado": f"{facturado - anulado:.2f}",
        "vendido": f"{facturado:.2f}",
        "anulado": f"{anulado:.2f}",
        "notas_credito": notas,
        "por_estado": {
            estado: {"cantidad": d["cantidad"], "importe": f"{d['importe']:.2f}"}
            for estado, d in por_estado.items()
        },
        "requieren_accion": por_estado.get(EstadoComprobante.RECHAZADO.value, {}).get("cantidad", 0)
        + por_estado.get(EstadoComprobante.PENDIENTE.value, {}).get("cantidad", 0),
    }


# --- alertas ---------------------------------------------------------------


def alertas_de(sesion: Session, negocio: Negocio, hoy: date | None = None) -> list[Alerta]:
    """Todo lo que requiere acción en este negocio, de lo más grave a lo menos."""
    jornada = hoy or fecha_emision_peru()
    encontradas: list[Alerta] = []
    encontradas += _boletas_sin_resumen(sesion, negocio, jornada)
    encontradas += _facturas_por_vencer(sesion, negocio, jornada)
    encontradas += _rechazados(sesion, negocio, jornada)
    encontradas += _pendientes(sesion, negocio, jornada)
    encontradas += _sin_actividad(sesion, negocio, jornada)
    encontradas += _certificado(negocio, jornada)
    encontradas += _licencia_por_vencer(negocio, jornada)
    encontradas += _cambio_de_tasa(negocio, jornada)
    encontradas += _respaldo(negocio)
    orden = {Severidad.CRITICA: 0, Severidad.ALTA: 1, Severidad.MEDIA: 2}
    encontradas = sorted(encontradas, key=lambda a: orden[a.severidad])
    return _con_lo_anotado(sesion, negocio, encontradas, jornada)


def _con_lo_anotado(
    sesion: Session, negocio: Negocio, alertas: list[Alerta], hoy: date
) -> list[Alerta]:
    """Pega a cada alerta lo que alguien anotó sobre ella, si hay algo.

    La anotación no cambia la alerta: una alerta asignada sigue siendo el
    mismo hecho, y una pospuesta también. Solo dice quién se ocupa y hasta
    cuándo se acordó no mirarla.
    """
    if not alertas:
        return alertas
    anotado = atencion.por_clave(sesion, negocio)
    if not anotado:
        return alertas
    return [
        replace(a, atencion=anotado[a.clave].como_dict(hoy)) if a.clave in anotado else a
        for a in alertas
    ]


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
            ComprobanteEmitido.resumen_ticket.is_(None),
            ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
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
            detalle = f"El plazo venció hace {abs(restantes)} día(s). " + _consecuencia(
                "Ya es una infracción del contribuyente.",
                "En producción ya sería una infracción del contribuyente.",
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
                dias_restantes=restantes,
                plazo_dias=DIAS_PLAZO_RESUMEN,
            )
        )
    return alertas


def _facturas_por_vencer(sesion: Session, negocio: Negocio, hoy: date) -> list[Alerta]:
    """Facturas, y notas que las corrigen, que SUNAT todavía no recibió.

    La boleta tiene siete días porque va en el resumen; la factura va sola y
    tiene tres. El aviso general de envíos pendientes no dice cuál se vence
    primero, y con una factura esa es la pregunta que importa.

    Las notas de una factura son las de serie F: las de una boleta van con B.
    """
    filas = sesion.execute(
        select(ComprobanteEmitido.fecha_emision, func.count(ComprobanteEmitido.id))
        .where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
            (ComprobanteEmitido.tipo == TipoComprobante.FACTURA.value)
            | (
                (ComprobanteEmitido.tipo == TipoComprobante.NOTA_CREDITO.value)
                & ComprobanteEmitido.serie.startswith("F")
            ),
        )
        .group_by(ComprobanteEmitido.fecha_emision)
    ).all()

    alertas = []
    for dia, cantidad in filas:
        vence = dia + timedelta(days=DIAS_PLAZO_FACTURA)
        restantes = (vence - hoy).days
        if restantes < 0:
            detalle = f"El plazo de SUNAT venció el {vence:%d/%m}. " + _consecuencia(
                "Lo no enviado ya no tiene calidad de factura electrónica, "
                "aunque el cliente la tenga.",
                "En producción ya no tendría calidad de factura electrónica.",
            )
            accion = "Revisar con el contador cómo regularizarla."
        else:
            cuando = "hoy" if restantes == 0 else f"hasta el {vence:%d/%m}"
            detalle = (
                f"SUNAT tiene que recibirla {cuando}. MINAT la reintenta sola; "
                "si sigue aquí, revisa la conexión."
            )
            accion = "Reintentar el envío."
        alertas.append(
            Alerta(
                tipo="factura_por_vencer",
                severidad=Severidad.CRITICA if restantes <= 1 else Severidad.ALTA,
                negocio_ruc=negocio.ruc,
                negocio_nombre=negocio.razon_social,
                titulo=f"{cantidad} factura(s) o nota(s) del {dia.isoformat()} sin llegar a SUNAT",
                detalle=detalle,
                accion=accion,
                referencia=dia.isoformat(),
                dias_restantes=restantes,
                plazo_dias=DIAS_PLAZO_FACTURA,
            )
        )
    return alertas


def _consecuencia(real: str, en_prueba: str) -> str:
    """Lo que acarrea un plazo vencido, dicho según el ambiente.

    En beta y en simulado lo emitido es de prueba: decir «infracción» a secas
    asustaría por algo que no tiene efecto legal, y confundiría una prueba
    con lo real.
    """
    if settings.SUNAT_ENV.strip().lower() == "produccion":
        return real
    return f"{en_prueba} Estos son de prueba ({settings.SUNAT_ENV}) y no tienen efecto legal."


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
    filas = sesion.execute(
        select(ComprobanteEmitido.codigo_sunat, ComprobanteEmitido.descripcion_sunat)
        .where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
        )
        .order_by(ComprobanteEmitido.id)
    ).all()
    a_revisar = [f for f in filas if requiere_revision(f.codigo_sunat)]
    cantidad = len(filas) - len(a_revisar)
    alertas = _en_revision(negocio, a_revisar)
    if not cantidad:
        return alertas
    detalle = (
        "Se entregaron al cliente y consumieron numeración, pero SUNAT no los tiene registrados."
    )
    if settings.MINAT_REINTENTO_MINUTOS > 0:
        detalle += (
            f" MINAT los reintenta solo cada {settings.MINAT_REINTENTO_MINUTOS} minutos; "
            "si la alerta sigue, SUNAT o la conexión siguen sin responder."
        )
    return [
        Alerta(
            tipo="envio_incompleto",
            severidad=Severidad.CRITICA,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo=f"{cantidad} comprobante(s) emitido(s) sin llegar a SUNAT",
            detalle=detalle,
            accion="Reintentar el envío.",
        ),
        *alertas,
    ]


def _en_revision(negocio: Negocio, filas: list) -> list[Alerta]:
    """Pendientes que MINAT no reenvía solo: reenviarlos daría lo mismo.

    Siguen sin informar a SUNAT, así que los plazos corren igual; por eso
    van como críticas y dicen qué corregir antes de apretar Reintentar.
    """
    sol = [f for f in filas if es_de_credenciales(f.codigo_sunat)]
    archivo = [f for f in filas if not es_de_credenciales(f.codigo_sunat)]
    alertas = []
    if sol:
        ultimo = sol[-1]
        alertas.append(
            Alerta(
                tipo="clave_sol_rechazada",
                severidad=Severidad.CRITICA,
                negocio_ruc=negocio.ruc,
                negocio_nombre=negocio.razon_social,
                titulo=f"SUNAT no acepta el usuario SOL: {len(sol)} comprobante(s) sin enviar",
                detalle=(
                    f"Respondió {ultimo.codigo_sunat}: {ultimo.descripcion_sunat}. MINAT no los "
                    "reenvía solo, para no trabar el usuario SOL con intentos fallidos."
                ),
                accion=(
                    "Revisar el usuario secundario y la Clave SOL del negocio y, ya corregidos, "
                    "apretar Reintentar."
                ),
            )
        )
    if archivo:
        ultimo = archivo[-1]
        alertas.append(
            Alerta(
                tipo="archivo_ilegible",
                severidad=Severidad.CRITICA,
                negocio_ruc=negocio.ruc,
                negocio_nombre=negocio.razon_social,
                titulo=f"SUNAT no pudo leer {len(archivo)} comprobante(s)",
                detalle=(
                    f"Respondió {ultimo.codigo_sunat}: {ultimo.descripcion_sunat}. Reenviar el "
                    "mismo archivo daría lo mismo: MINAT no lo reenvía solo."
                ),
                accion="Avisar a soporte. Corregido el problema, apretar Reintentar.",
            )
        )
    return alertas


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


# --- panel maestro ---------------------------------------------------------
#
# Todo lo de abajo cruza inquilinos, y por eso vive detrás de la llave de
# administración. Las consultas de arriba parten siempre de un `negocio`;
# estas parten de la tabla entera, que es justo lo que un inquilino nunca
# debe poder hacer.


def _estado_operativo(alertas: list[Alerta], emitidos_historicos: int) -> str:
    """Cómo se ve el negocio desde la consola, en una palabra."""
    if not emitidos_historicos:
        return "sin_emitir"
    if any(a.severidad is Severidad.CRITICA for a in alertas):
        return "critico"
    if alertas:
        return "atencion"
    return "ok"


# Abrir un .pfx cuesta un descifrado con derivación de clave. En el panorama
# eso se pagaría una vez por negocio y por petición, así que se recuerda por
# archivo y fecha de modificación: si el negocio sube uno nuevo, cambia.
_VIGENCIAS: dict[tuple[str, float], date] = {}


def vigencia_certificado(negocio: Negocio, hoy: date | None = None) -> dict | None:
    """Cuándo vence el certificado del negocio, leído del propio archivo.

    Devuelve None si el negocio no tiene certificado cargado o si el archivo
    no se puede abrir; eso último ya lo reporta el envío con un 503, y aquí
    no debe tumbar la lectura del panel.
    """
    if not negocio.certificado_ruta:
        return None
    ruta = Path(negocio.certificado_ruta)
    try:
        clave = (str(ruta), ruta.stat().st_mtime)
    except OSError:
        return None

    vence = _VIGENCIAS.get(clave)
    if vence is None:
        try:
            vence = CertificadoDigital.desde_pfx(
                ruta, negocio.certificado_password or None
            ).vence_el
        except (ErrorDeFirma, ErrorDeSecreto):
            return None
        _VIGENCIAS[clave] = vence

    jornada = hoy or fecha_emision_peru()
    restantes = (vence - jornada).days
    return {
        "vence": vence.isoformat(),
        "dias_restantes": restantes,
        "vencido": restantes < 0,
        "por_vencer": 0 <= restantes <= DIAS_AVISO_CERTIFICADO,
    }


def actividad_reciente(
    sesion: Session, negocio: Negocio, hasta: date | None = None, dias: int = 7
) -> list[dict]:
    """Los últimos días del negocio: cuánto emitió y si informó sus boletas.

    Incluye los días en cero a propósito: un día sin emitir es justamente lo
    que hay que ver, y si no aparece la fila, no se ve.
    """
    fin = hasta or fecha_emision_peru()
    inicio = fin - timedelta(days=dias - 1)

    ventas = {
        fila[0]: (fila[1], fila[2])
        for fila in sesion.execute(
            select(
                ComprobanteEmitido.fecha_emision,
                func.count(ComprobanteEmitido.id),
                func.coalesce(func.sum(ComprobanteEmitido.importe_total), 0),
            )
            .where(
                ComprobanteEmitido.negocio_id == negocio.id,
                ComprobanteEmitido.fecha_emision >= inicio,
                ComprobanteEmitido.fecha_emision <= fin,
                ComprobanteEmitido.estado != EstadoComprobante.RECHAZADO.value,
            )
            .group_by(ComprobanteEmitido.fecha_emision)
        ).all()
    }
    resumenes: dict[date, list[dict]] = {}
    for fila in sesion.scalars(
        select(ResumenEnviado).where(
            ResumenEnviado.negocio_id == negocio.id,
            ResumenEnviado.fecha_referencia >= inicio,
            ResumenEnviado.fecha_referencia <= fin,
        )
    ).all():
        resumenes.setdefault(fila.fecha_referencia, []).append(
            {"identificador": fila.identificador, "estado": fila.estado}
        )

    dias_listados = []
    for salto in range(dias):
        jornada = fin - timedelta(days=salto)
        cantidad, importe = ventas.get(jornada, (0, 0))
        dias_listados.append(
            {
                "fecha": jornada.isoformat(),
                "emitidos": cantidad,
                "facturado": f"{Decimal(importe):.2f}",
                "resumenes": resumenes.get(jornada, []),
            }
        )
    return dias_listados


def series_de(sesion: Session, negocio: Negocio) -> list[dict]:
    """Las series del negocio y el número que sigue en cada una."""
    filas = sesion.scalars(
        select(Serie).where(Serie.negocio_id == negocio.id).order_by(Serie.serie)
    ).all()
    nombres = {"01": "Facturas (clientes con RUC)", "03": "Boletas de venta"}
    return [
        {
            "serie": fila.serie,
            "tipo": fila.tipo,
            "uso": nombres.get(fila.tipo, fila.tipo),
            "emitidos": fila.ultimo_numero,
            "siguiente": f"{fila.ultimo_numero + 1:08d}",
        }
        for fila in filas
    ]


def _listo_para_produccion(negocio: Negocio, hoy: date | None = None) -> dict:
    """Qué le falta al negocio para emitir de verdad, punto por punto.

    Los dos requisitos duros son un certificado vigente y la Clave SOL
    propia; la interfaz enlazada no es para emitir, pero sí para que el
    dueño abra su sistema, así que se reporta al lado.
    """
    cert = vigencia_certificado(negocio, hoy)
    cert_ok = bool(cert and not cert["vencido"])
    sol_ok = bool(negocio.sunat_usuario and negocio.sunat_password)
    return {
        "certificado_ok": cert_ok,
        "certificado_por_vencer": bool(cert and cert.get("por_vencer")),
        "clave_sol_ok": sol_ok,
        "interfaz_ok": bool(negocio.interfaz),
        "listo": cert_ok and sol_ok,
    }


def ficha_de_negocio(sesion: Session, negocio: Negocio, hoy: date | None = None) -> dict:
    """Una línea de la lista de negocios del panel maestro."""
    jornada = hoy or fecha_emision_peru()
    dia = resumen_del_dia(sesion, negocio, jornada)
    alertas = alertas_de(sesion, negocio, jornada)

    historicos = sesion.scalar(
        select(func.count(ComprobanteEmitido.id)).where(ComprobanteEmitido.negocio_id == negocio.id)
    )
    ultimo_resumen = sesion.scalar(
        select(ResumenEnviado)
        .where(
            ResumenEnviado.negocio_id == negocio.id,
            ResumenEnviado.fecha_referencia == jornada,
        )
        .order_by(ResumenEnviado.correlativo.desc())
        .limit(1)
    )
    ultimo = sesion.scalar(
        select(ComprobanteEmitido)
        .where(ComprobanteEmitido.negocio_id == negocio.id)
        .order_by(ComprobanteEmitido.emitido_en.desc(), ComprobanteEmitido.id.desc())
        .limit(1)
    )
    return {
        "ruc": negocio.ruc,
        "nombre": negocio.razon_social,
        "nombre_comercial": negocio.nombre_comercial,
        "segmento": negocio.segmento,
        "distrito": negocio.distrito,
        "provincia": negocio.provincia,
        "direccion": negocio.direccion,
        "activo": negocio.activo,
        "tasa_igv": f"{negocio.tasa_igv_en(jornada):.2f}",
        # El cambio que viene, si hay uno programado y todavía no rige.
        "tasa_programada": (
            {
                "tasa_igv": f"{negocio.tasa_igv_programada:.2f}",
                "desde": negocio.tasa_igv_desde.isoformat(),
            }
            if negocio.tasa_igv_programada is not None
            and negocio.tasa_igv_desde
            and negocio.tasa_igv_desde > jornada
            else None
        ),
        "interfaz": interfaces.como_dict(interfaces.obtener(negocio.interfaz)),
        "alta": negocio.creado_en.date().isoformat(),
        "certificado": vigencia_certificado(negocio, jornada),
        # Lo que falta para emitir en producción: un certificado vigente y la
        # Clave SOL propia. Convierte "¿está listo?" en algo que se ve.
        "produccion": _listo_para_produccion(negocio, jornada),
        # La suscripción: hasta cuándo está pagada y si puede emitir hoy.
        "licencia": _licencia.estado_de(negocio, jornada),
        "emitidos_hoy": dia["emitidos"],
        "facturado_hoy": dia["facturado"],
        "requieren_accion": dia["requieren_accion"],
        "emitidos_historicos": historicos or 0,
        "alertas": len(alertas),
        "alertas_criticas": sum(1 for a in alertas if a.severidad is Severidad.CRITICA),
        "estado": _estado_operativo(alertas, historicos or 0),
        "resumen_del_dia": (
            {"identificador": ultimo_resumen.identificador, "estado": ultimo_resumen.estado}
            if ultimo_resumen
            else None
        ),
        "ultimo": (
            {
                "comprobante": ultimo.numeracion,
                "tipo": ultimo.tipo,
                "estado": ultimo.estado,
                "emitido_en": ultimo.emitido_en.isoformat(),
            }
            if ultimo
            else None
        ),
    }


def panorama(sesion: Session, hoy: date | None = None) -> dict:
    """El estado de toda la cartera en una sola lectura."""
    jornada = hoy or fecha_emision_peru()
    fichas = [
        ficha_de_negocio(sesion, negocio, jornada)
        for negocio in sesion.scalars(select(Negocio).order_by(Negocio.razon_social)).all()
    ]
    alertas = alertas_de_todos(sesion, jornada)
    return {
        "fecha": jornada.isoformat(),
        "negocios": len(fichas),
        "negocios_activos": sum(1 for f in fichas if f["activo"]),
        "negocios_con_alerta": sum(1 for f in fichas if f["alertas"]),
        "emitidos": sum(f["emitidos_hoy"] for f in fichas),
        "facturado": f"{sum(Decimal(f['facturado_hoy']) for f in fichas):.2f}",
        "requieren_accion": sum(f["requieren_accion"] for f in fichas),
        "alertas": {
            "total": len(alertas),
            "criticas": sum(1 for a in alertas if a.severidad is Severidad.CRITICA),
            "altas": sum(1 for a in alertas if a.severidad is Severidad.ALTA),
            "medias": sum(1 for a in alertas if a.severidad is Severidad.MEDIA),
        },
        "fichas": fichas,
    }


def comprobantes_de_todos(
    sesion: Session,
    *,
    desde: date | None = None,
    hasta: date | None = None,
    estado: str | None = None,
    tipo: str | None = None,
    ruc: str | None = None,
    limite: int = 200,
    desplazamiento: int = 0,
) -> list[tuple[ComprobanteEmitido, Negocio]]:
    """Comprobantes de toda la cartera, del más reciente al más antiguo."""
    consulta = select(ComprobanteEmitido, Negocio).join(
        Negocio, Negocio.id == ComprobanteEmitido.negocio_id
    )
    if desde:
        consulta = consulta.where(ComprobanteEmitido.fecha_emision >= desde)
    if hasta:
        consulta = consulta.where(ComprobanteEmitido.fecha_emision <= hasta)
    if estado:
        consulta = consulta.where(ComprobanteEmitido.estado == estado)
    if tipo:
        consulta = consulta.where(ComprobanteEmitido.tipo == tipo)
    if ruc:
        consulta = consulta.where(Negocio.ruc == ruc)
    consulta = consulta.order_by(ComprobanteEmitido.emitido_en.desc(), ComprobanteEmitido.id.desc())
    return list(sesion.execute(consulta.limit(min(limite, 500)).offset(desplazamiento)).all())


def certificado_ilegible(negocio: Negocio) -> str | None:
    """Por qué el certificado cargado no sirve para firmar; None si sirve o no hay.

    Antes no había alerta para esto: `vigencia_certificado` devuelve None y
    el negocio se enteraba con la primera venta rechazada en la caja. Así
    pasaron sin aviso dos certificados que las pruebas pisaron en la carpeta
    real. Se recuerda por archivo y por contraseña guardada, para no abrir
    el .pfx en cada vistazo al panel.
    """
    if not negocio.certificado_ruta:
        return None
    ruta = Path(negocio.certificado_ruta)
    try:
        clave = (str(ruta), ruta.stat().st_mtime, negocio.certificado_password_cifrada)
    except OSError:
        return "no está el archivo"
    if clave not in _ILEGIBLES:
        try:
            CertificadoDigital.desde_pfx(ruta, negocio.certificado_password or None)
            _ILEGIBLES[clave] = None
        except ErrorDeSecreto:
            _ILEGIBLES[clave] = "su contraseña no abre con la llave maestra de este equipo"
        except ErrorDeFirma:
            _ILEGIBLES[clave] = "no abre con la contraseña guardada"
    return _ILEGIBLES[clave]


_ILEGIBLES: dict[tuple, str | None] = {}


def _licencia_por_vencer(negocio: Negocio, hoy: date) -> list[Alerta]:
    """Vencida la gracia, la caja deja de emitir: hay que verlo venir.

    Solo cuando la licencia se exige (producción, salvo que el .env diga
    otra cosa): en beta no bloquea nada y avisar sería ruido.
    """
    if not settings.exige_licencia:
        return []
    estado = _licencia.estado_de(negocio, hoy)
    restantes = estado["dias_restantes"]
    if estado["estado"] == "al_dia" and restantes > DIAS_AVISO_LICENCIA:
        return []

    if estado["estado"] == "sin_licencia":
        titulo = "El negocio no tiene licencia"
        detalle = "Sin licencia vigente MINAT no emite comprobantes nuevos."
        severidad = Severidad.CRITICA
    elif estado["estado"] == "vencida":
        titulo = f"La licencia venció el {estado['hasta']}"
        detalle = (
            "Pasaron los días de gracia: MINAT ya no emite comprobantes nuevos. Lo emitido "
            "sigue guardado y se puede consultar."
        )
        severidad = Severidad.CRITICA
    elif estado["estado"] == "en_gracia":
        ultimo = date.fromisoformat(estado["hasta"]) + timedelta(days=_licencia.GRACIA_DIAS)
        titulo = f"La licencia venció el {estado['hasta']}"
        detalle = (
            f"Está en sus días de gracia: emite hasta el {ultimo.isoformat()}. Después la caja "
            "deja de emitir."
        )
        severidad = Severidad.CRITICA
    else:
        titulo = f"La licencia vence en {restantes} día(s)"
        detalle = (
            f"Vence el {estado['hasta']}. Después quedan {_licencia.GRACIA_DIAS} días de gracia "
            "y la caja deja de emitir."
        )
        severidad = Severidad.ALTA
    return [
        Alerta(
            tipo="licencia",
            severidad=severidad,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo=titulo,
            detalle=detalle,
            accion="Cargar el código de licencia nuevo en la ficha del negocio.",
            referencia=estado["hasta"],
            dias_restantes=restantes,
        )
    ]


def _cambio_de_tasa(negocio: Negocio, hoy: date) -> list[Alerta]:
    """Una semana antes de que cambie la tasa programada, que se vea.

    El cambio es automático; el aviso es para que el dueño ajuste sus
    precios y el contador sepa desde cuándo (auditoría, AUD-04).
    """
    desde = negocio.tasa_igv_desde
    if negocio.tasa_igv_programada is None or not desde:
        return []
    restantes = (desde - hoy).days
    if restantes < 0 or restantes > DIAS_AVISO_TASA:
        return []
    cuando = "hoy" if restantes == 0 else f"en {restantes} día(s)"
    return [
        Alerta(
            tipo="cambio_de_tasa",
            severidad=Severidad.MEDIA,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo=f"La tasa de IGV pasa a {negocio.tasa_igv_programada:.2f}% {cuando}",
            detalle=(
                f"Desde el {desde:%d/%m/%Y} los comprobantes salen con "
                f"{negocio.tasa_igv_programada:.2f}% en vez de {negocio.tasa_igv:.2f}%. MINAT lo "
                "cambia solo; revisa los precios con el dueño."
            ),
            accion="Confirmar con el contador y ajustar los precios si hace falta.",
            referencia=desde.isoformat(),
            dias_restantes=restantes,
        )
    ]


def _certificado(negocio: Negocio, hoy: date) -> list[Alerta]:
    """Vencido, el negocio deja de emitir de golpe. Renovarlo toma días."""
    motivo = certificado_ilegible(negocio)
    if motivo:
        return [
            Alerta(
                tipo="certificado_ilegible",
                severidad=Severidad.CRITICA,
                negocio_ruc=negocio.ruc,
                negocio_nombre=negocio.razon_social,
                titulo="El certificado digital no se puede usar",
                detalle=(
                    f"{Path(negocio.certificado_ruta).name}: {motivo}. Así el negocio no "
                    "puede firmar ningún comprobante."
                ),
                accion="Volver a cargar el certificado y su contraseña desde la consola.",
            )
        ]
    vigencia = vigencia_certificado(negocio, hoy)
    if vigencia is None or not (vigencia["vencido"] or vigencia["por_vencer"]):
        return []
    restantes = vigencia["dias_restantes"]
    if vigencia["vencido"]:
        titulo = f"El certificado digital venció hace {abs(restantes)} día(s)"
        detalle = "Sin certificado vigente el negocio no puede emitir ningún comprobante."
        severidad = Severidad.CRITICA
    else:
        titulo = f"El certificado digital vence en {restantes} día(s)"
        detalle = f"Vence el {vigencia['vence']}. Vencido, el negocio deja de emitir."
        severidad = Severidad.CRITICA if restantes <= 7 else Severidad.MEDIA
    return [
        Alerta(
            tipo="certificado_por_vencer",
            severidad=severidad,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo=titulo,
            detalle=detalle,
            accion="Pedirle al negocio el certificado nuevo y cargarlo en MINAT.",
            referencia=vigencia["vence"],
        )
    ]


def _respaldo(negocio: Negocio) -> list[Alerta]:
    """Sin respaldo, un disco que falla se lleva lo emitido y la numeración.

    Es de la instalación y no del negocio, pero el que tiene que enterarse
    es el dueño: le llega en su bandeja. Sin respaldo configurado solo se
    avisa en producción; en beta y en las pruebas sería ruido.
    """
    info = respaldo.estado()
    if info["configurado"]:
        if not info["error"]:
            return []
        severidad = Severidad.ALTA
        titulo = "El respaldo de la base está fallando"
        detalle = f"La última foto de la base no se pudo guardar: {info['error']}"
        accion = "Revisar que la carpeta de respaldo exista y tenga espacio."
    elif settings.SUNAT_ENV.strip().lower() == "produccion":
        severidad = Severidad.CRITICA
        titulo = "Este equipo no tiene respaldo"
        detalle = (
            "Los comprobantes, sus constancias y la numeración solo viven en este disco. "
            "Si falla, no hay desde dónde restaurar."
        )
        accion = (
            "Configurar MINAT_RESPALDO_RUTA hacia una carpeta sincronizada o un disco "
            "externo, y ensayar la restauración."
        )
    else:
        return []
    return [
        Alerta(
            tipo="respaldo",
            severidad=severidad,
            negocio_ruc=negocio.ruc,
            negocio_nombre=negocio.razon_social,
            titulo=titulo,
            detalle=detalle,
            accion=accion,
        )
    ]


# Alertas de la instalación entera: en la bandeja del maestro van una vez,
# no una por cada negocio que atiende ese equipo.
ALERTAS_DE_LA_INSTALACION = frozenset({"respaldo"})


def alertas_de_todos(sesion: Session, hoy: date | None = None) -> list[Alerta]:
    """Bandeja del panel maestro: todos los negocios activos."""
    negocios = sesion.scalars(select(Negocio).where(Negocio.activo.is_(True))).all()
    todas: list[Alerta] = []
    vistas: set[str] = set()
    for negocio in negocios:
        for alerta in alertas_de(sesion, negocio, hoy):
            if alerta.tipo in ALERTAS_DE_LA_INSTALACION:
                if alerta.tipo in vistas:
                    continue
                vistas.add(alerta.tipo)
            todas.append(alerta)
    orden = {Severidad.CRITICA: 0, Severidad.ALTA: 1, Severidad.MEDIA: 2}
    return sorted(todas, key=lambda a: orden[a.severidad])


__all__ = [
    "DIAS_AVISO_CERTIFICADO",
    "DIAS_PLAZO_RESUMEN",
    "Alerta",
    "Severidad",
    "actividad_reciente",
    "alertas_de",
    "alertas_de_todos",
    "buscar_comprobante",
    "comprobantes_de_todos",
    "ficha_de_negocio",
    "listar_comprobantes",
    "panorama",
    "resumen_del_dia",
    "series_de",
    "vigencia_certificado",
]
