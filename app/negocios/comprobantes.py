"""Registro de lo que cada negocio emitió.

Sin esto MINAT emite y olvida: el CDR queda en disco y no hay nada que
consultar. Esta tabla es la que responde "¿emitieron todo hoy?", "¿qué
rechazó SUNAT?" y "el cliente dice que no le llegó su boleta".

Es además el **registro de ventas** del negocio: cada fila es un comprobante
aceptado con su constancia. Ese es el puente natural hacia el servicio
contable.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    event,
    inspect,
    select,
)
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.comprobante import ComprobanteCalculado
from app.tributacion.domain.enums import Moneda, TipoComprobante
from app.tributacion.domain.resumen import ResumenDiario
from app.tributacion.domain.tiempo import ahora_peru_naive
from app.tributacion.sunat.cdr import ConstanciaRecepcion, EstadoComprobante, requiere_revision
from app.tributacion.sunat.numero_letras import monto_en_letras

IMPORTE = Numeric(14, 2)


class ComprobanteEmitido(Base):
    """Un comprobante que MINAT emitió, con lo que respondió SUNAT.

    La restricción de unicidad sobre (negocio, tipo, serie, número) es la
    última red bajo el correlativo: aunque un error en otra capa intentara
    repetir un número, la base no lo permite.
    """

    __tablename__ = "comprobantes"
    __table_args__ = (
        UniqueConstraint(
            "negocio_id", "tipo", "serie", "numero", name="uq_comprobante_por_negocio"
        ),
        # La red bajo el cobro doble. Es único por negocio, y los nulos no
        # chocan entre sí: quien no manda referencia —la caja de MINAT, un
        # curl a mano— no queda limitado a un comprobante.
        Index(
            "uq_comprobante_por_referencia",
            "negocio_id",
            "referencia_externa",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)

    tipo: Mapped[str] = mapped_column(String(2), index=True)
    serie: Mapped[str] = mapped_column(String(4))
    numero: Mapped[int] = mapped_column(Integer)

    fecha_emision: Mapped[date] = mapped_column(Date, index=True)
    emitido_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)

    cliente_tipo_documento: Mapped[str] = mapped_column(String(1))
    cliente_numero_documento: Mapped[str] = mapped_column(String(20))
    cliente_nombre: Mapped[str] = mapped_column(String(1500))

    moneda: Mapped[str] = mapped_column(String(3), default="PEN")
    # Solo si se cobró en otra moneda. Se guarda porque es lo que la nota
    # de crédito tiene que copiar: una nota que revierte una factura en
    # dólares con el tipo de cambio de HOY no revierte el mismo importe.
    tipo_cambio: Mapped[str | None] = mapped_column(String(16), default=None)
    total_gravado: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_exonerado: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_inafecto: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_exportacion: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_gratuito: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    total_igv: Mapped[Decimal] = mapped_column(IMPORTE, default=0)
    importe_total: Mapped[Decimal] = mapped_column(IMPORTE, default=0)

    estado: Mapped[str] = mapped_column(String(30), index=True)
    codigo_sunat: Mapped[str | None] = mapped_column(String(10), default=None)
    descripcion_sunat: Mapped[str | None] = mapped_column(String(500), default=None)
    observaciones_json: Mapped[str] = mapped_column(Text, default="[]")

    # Las líneas tal como se calcularon. Sin esto el registro sabe cuánto se
    # cobró pero no qué se vendió, y no se puede reimprimir un comprobante
    # ni responder "el cliente dice que le cobraron de más".
    items_json: Mapped[str] = mapped_column(Text, default="[]")

    # El XML firmado que se envió y la constancia que volvió. El XML es el
    # documento: el contribuyente está obligado a conservarlo, y sin él no
    # hay nada que reenviar ni que entregarle al cliente.
    xml_archivo: Mapped[str | None] = mapped_column(String(300), default=None)

    # El "valor resumen" del papel: el ds:DigestValue del XML que se envió.
    # Va en el ticket y dentro del QR (RS 113-2018, anexo 6.2 y 6.4).
    hash_firma: Mapped[str | None] = mapped_column(String(200), default=None)
    cdr_archivo: Mapped[str | None] = mapped_column(String(300), default=None)

    # Para boletas: en qué resumen diario se informó. Vacío significa que
    # todavía no se informó, y eso es lo que dispara la alerta más grave.
    #
    # Son dos campos porque el resumen es asíncrono. Al enviarlo SUNAT
    # devuelve un ticket, no una constancia: hasta consultarlo no se sabe si
    # quedó informado. `resumen_ticket` dice "ya se envió, está en camino";
    # `resumen_diario` dice "SUNAT lo aceptó". Marcar informado al enviar
    # apagaría la alerta aunque el resumen terminara rechazado.
    resumen_ticket: Mapped[str | None] = mapped_column(String(30), default=None, index=True)
    resumen_diario: Mapped[str | None] = mapped_column(String(20), default=None)

    # Cómo llama a esta venta el sistema que la originó: el número de cuenta
    # del POS del local, por ejemplo.
    #
    # Existe para que reintentar sea seguro. Cuando la caja pide emitir y no
    # le llega respuesta —se cortó el wifi justo ahí— no puede saber si el
    # comprobante salió o no. Sin esto, la cajera vuelve a darle a cobrar y
    # el cliente termina con dos boletas; con esto, el segundo intento
    # devuelve la misma que ya se emitió.
    referencia_externa: Mapped[str | None] = mapped_column(String(60), default=None)

    # Solo en las notas de crédito: qué documento corrigen, como
    # "03-B001-00000016". Guardarlo acá permite dos cosas que si no
    # costarían leer todos los XML: saber de un vistazo si una boleta ya
    # fue anulada, y negarse a anularla dos veces.
    afecta_a: Mapped[str | None] = mapped_column(String(30), default=None, index=True)

    negocio: Mapped[Negocio] = relationship()

    @property
    def numeracion(self) -> str:
        return f"{self.serie}-{self.numero:08d}"

    @property
    def observaciones(self) -> list[dict]:
        return json.loads(self.observaciones_json or "[]")

    @property
    def items(self) -> list[dict]:
        return json.loads(self.items_json or "[]")

    @property
    def aceptado(self) -> bool:
        return self.estado != EstadoComprobante.RECHAZADO.value

    @property
    def requiere_revision(self) -> bool:
        """Pendiente con una respuesta de SUNAT que reenviarlo solo no arregla.

        No es un estado aparte a propósito: sigue sin informar, igual que
        cualquier pendiente, y los plazos y el resumen lo tratan como tal.
        Lo único que cambia es que el reintento automático no lo toca.
        """
        return self.estado == EstadoComprobante.PENDIENTE.value and requiere_revision(
            self.codigo_sunat
        )

    def como_dict(self) -> dict:
        """Forma en que lo consume el panel."""
        return {
            "comprobante": self.numeracion,
            "tipo": self.tipo,
            # Solo en las notas de crédito: qué documento corrigen. Sin esto
            # el panel muestra una anulación con la misma cara que una venta.
            "afecta_a": self.afecta_a,
            "fecha_emision": self.fecha_emision.isoformat(),
            "emitido_en": self.emitido_en.isoformat(),
            "cliente": {
                "tipo_documento": self.cliente_tipo_documento,
                "numero_documento": self.cliente_numero_documento,
                "nombre": self.cliente_nombre,
            },
            "moneda": self.moneda,
            "tipo_cambio": self.tipo_cambio,
            "totales": {
                "gravado": f"{self.total_gravado:.2f}",
                "exonerado": f"{self.total_exonerado:.2f}",
                "inafecto": f"{self.total_inafecto:.2f}",
                "exportacion": f"{self.total_exportacion:.2f}",
                "gratuito": f"{self.total_gratuito:.2f}",
                "igv": f"{self.total_igv:.2f}",
                "importe_total": f"{self.importe_total:.2f}",
            },
            # Con la misma función que el ticket impreso: la consola no
            # calcula nada que el comprobante diga distinto.
            "en_letras": monto_en_letras(self.importe_total, Moneda(self.moneda)),
            "estado": self.estado,
            "aceptado": self.aceptado,
            "requiere_revision": self.requiere_revision,
            "codigo_sunat": self.codigo_sunat,
            "descripcion_sunat": self.descripcion_sunat,
            "items": self.items,
            "observaciones": self.observaciones,
            "hash_firma": self.hash_firma,
            "tiene_xml": bool(self.xml_archivo),
            "tiene_cdr": bool(self.cdr_archivo),
            "resumen_ticket": self.resumen_ticket,
            "resumen_diario": self.resumen_diario,
        }


class EventoDeComprobante(Base):
    """Un cambio de estado de un comprobante: qué era, qué pasó a ser y cuándo.

    El registro de arriba dice cómo está cada comprobante AHORA. Esto dice
    cómo llegó ahí: "pendiente a las 13:02 porque SUNAT no contestó,
    pendiente con 0109 a las 13:07, aceptado a las 13:12". Es lo que se le
    muestra a un contador o a SUNAT cuando preguntan por qué una boleta se
    informó tarde, y lo único que explica un hueco o un rechazo meses
    después.

    Nadie lo escribe a mano: lo anota `_anotar_cambios` en cada flush, venga
    el cambio de la emisión, del reintento o de cualquier camino futuro. Un
    historial que depende de que cada función se acuerde de escribirlo es un
    historial con huecos.
    """

    __tablename__ = "comprobante_eventos"

    id: Mapped[int] = mapped_column(primary_key=True)
    comprobante_id: Mapped[int] = mapped_column(ForeignKey("comprobantes.id"), index=True)
    en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    estado: Mapped[str] = mapped_column(String(30))
    # Vacío en el primer evento: el comprobante acaba de nacer.
    estado_anterior: Mapped[str | None] = mapped_column(String(30), default=None)
    codigo_sunat: Mapped[str | None] = mapped_column(String(10), default=None)
    detalle: Mapped[str | None] = mapped_column(String(500), default=None)

    comprobante: Mapped[ComprobanteEmitido] = relationship()

    def como_dict(self) -> dict:
        return {
            "en": self.en.isoformat(),
            "estado": self.estado,
            "estado_anterior": self.estado_anterior,
            "codigo_sunat": self.codigo_sunat,
            "detalle": self.detalle,
        }


@event.listens_for(Session, "before_flush")
def _anotar_cambios(sesion: Session, _contexto, _instancias) -> None:
    """Anota un evento por cada comprobante que nace o cambia de estado.

    También cuando cambia solo el código de SUNAT: un pendiente que pasa de
    "sin respuesta" a "SUNAT dijo 0109" sigue pendiente, pero ya no por lo
    mismo, y eso es justo lo que alguien va a preguntar.
    """
    for fila in [*sesion.new, *sesion.dirty]:
        if not isinstance(fila, ComprobanteEmitido):
            continue
        if fila in sesion.new:
            anterior = None
        else:
            estado = inspect(fila).attrs.estado.history
            codigo = inspect(fila).attrs.codigo_sunat.history
            if not estado.has_changes() and not codigo.has_changes():
                continue
            anterior = estado.deleted[0] if estado.deleted else fila.estado
        sesion.add(
            EventoDeComprobante(
                comprobante=fila,
                estado=fila.estado,
                estado_anterior=anterior,
                codigo_sunat=fila.codigo_sunat,
                detalle=(fila.descripcion_sunat or None) and fila.descripcion_sunat[:500],
            )
        )


def historial_de(sesion: Session, fila: ComprobanteEmitido) -> list[dict]:
    """Los cambios de estado de un comprobante, del primero al último."""
    eventos = sesion.scalars(
        select(EventoDeComprobante)
        .where(EventoDeComprobante.comprobante_id == fila.id)
        .order_by(EventoDeComprobante.id)
    )
    return [evento.como_dict() for evento in eventos]


def _linea(item) -> dict:
    """Una línea del comprobante, con los importes ya redondeados a texto.

    Se guarda como texto y no como número por lo mismo que se recibe como
    texto: un float en JSON reintroduce el error de redondeo que el motor
    acaba de evitar.
    """
    return {
        "codigo": item.codigo,
        "descripcion": item.descripcion,
        "unidad_medida": item.unidad_medida.value,
        "cantidad": f"{item.cantidad:f}".rstrip("0").rstrip(".") or "0",
        "precio_unitario": f"{item.precio_venta_unitario:.2f}",
        "valor_unitario": f"{item.valor_unitario:.2f}",
        "afectacion_igv": item.afectacion_igv.value,
        "tasa_igv": f"{item.tasa_igv:.2f}",
        "descuento": f"{item.descuento:.2f}",
        "valor_venta": f"{item.valor_venta:.2f}",
        "igv": f"{item.igv:.2f}",
        "importe": f"{item.importe_final:.2f}",
    }


def registrar(
    negocio: Negocio,
    calculado: ComprobanteCalculado,
    constancia: ConstanciaRecepcion | None,
    cdr_archivo: str | None = None,
    xml_archivo: str | None = None,
    hash_firma: str | None = None,
    referencia_externa: str | None = None,
) -> ComprobanteEmitido:
    """Arma la fila a partir de lo emitido y lo que respondió SUNAT.

    `constancia` en None significa que el envío no llegó a completarse
    (SUNAT caída, corte de red). El comprobante queda como *pendiente*: se
    emitió y consumió su número, pero todavía no está informado.
    """
    comprobante = calculado.comprobante
    totales = calculado.totales
    estado = constancia.estado if constancia is not None else EstadoComprobante.PENDIENTE
    return ComprobanteEmitido(
        negocio_id=negocio.id,
        tipo=comprobante.tipo.value,
        serie=comprobante.serie,
        numero=comprobante.numero,
        fecha_emision=comprobante.fecha_emision,
        cliente_tipo_documento=comprobante.cliente.tipo_documento.value,
        cliente_numero_documento=comprobante.cliente.numero_documento,
        cliente_nombre=comprobante.cliente.nombre_razon_social,
        moneda=comprobante.moneda.value,
        tipo_cambio=(
            f"{comprobante.tipo_cambio:.3f}" if comprobante.tipo_cambio is not None else None
        ),
        total_gravado=totales.total_gravado,
        total_exonerado=totales.total_exonerado,
        total_inafecto=totales.total_inafecto,
        total_exportacion=totales.total_exportacion,
        total_gratuito=totales.total_gratuito,
        total_igv=totales.total_igv,
        importe_total=totales.importe_total,
        estado=estado.value,
        codigo_sunat=constancia.codigo if constancia else None,
        descripcion_sunat=constancia.descripcion if constancia else None,
        observaciones_json=_observaciones_json(constancia),
        items_json=json.dumps([_linea(item) for item in calculado.items], ensure_ascii=False),
        referencia_externa=referencia_externa,
        afecta_a=(comprobante.nota.afectado.numeracion_con_tipo if comprobante.nota else None),
        xml_archivo=xml_archivo,
        hash_firma=hash_firma,
        cdr_archivo=cdr_archivo,
    )


def _observaciones_json(constancia: ConstanciaRecepcion | None) -> str:
    return json.dumps(
        [
            {"codigo": o.codigo, "descripcion": o.descripcion}
            for o in (constancia.observaciones if constancia else [])
        ],
        ensure_ascii=False,
    )


def anotar_constancia(
    fila: ComprobanteEmitido, constancia: ConstanciaRecepcion, cdr_archivo: str
) -> None:
    """Le pone a un comprobante pendiente lo que SUNAT terminó respondiendo.

    Es la otra mitad de `registrar`: aquella crea la fila sin constancia
    cuando el envío se cae, esta la completa cuando por fin llega.

    Si la constancia es un rechazo se suelta la referencia de la venta, por
    lo mismo que en la emisión: un comprobante rechazado no cuenta como
    emitido, y la caja tiene que poder volver a cobrar esa cuenta con los
    datos corregidos.
    """
    fila.estado = constancia.estado.value
    fila.codigo_sunat = constancia.codigo
    fila.descripcion_sunat = (constancia.descripcion or "")[:500]
    fila.observaciones_json = _observaciones_json(constancia)
    fila.cdr_archivo = cdr_archivo
    if not constancia.aceptado:
        fila.referencia_externa = None


def marcar_rechazado(fila: ComprobanteEmitido, codigo: str, mensaje: str) -> None:
    """SUNAT rechazó el comprobante con un SOAP Fault, sin constancia.

    Igual que un rechazo en la constancia: se suelta la referencia de la
    venta para que la caja pueda cobrarla de nuevo, corregida.
    """
    fila.estado = EstadoComprobante.RECHAZADO.value
    fila.codigo_sunat = codigo
    fila.descripcion_sunat = mensaje[:500]
    fila.referencia_externa = None


def _boletas_del_resumen(
    sesion: Session, negocio: Negocio, resumen: ResumenDiario
) -> list[ComprobanteEmitido]:
    """Las filas que corresponden a las líneas del resumen.

    Se buscan por (serie, número): es la única identidad que comparten el
    resumen y el registro. Una línea que no encuentre su fila no es un
    error del envío —el resumen ya viajó—, pero sí queda sin marcar, y la
    alerta seguirá encendida hasta que alguien mire por qué.
    """
    claves = {(linea.serie, linea.numero) for linea in resumen.lineas}
    if not claves:
        return []
    filas = sesion.scalars(
        select(ComprobanteEmitido).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.fecha_emision == resumen.fecha_emision,
            ComprobanteEmitido.tipo == TipoComprobante.BOLETA.value,
        )
    ).all()
    return [fila for fila in filas if (fila.serie, fila.numero) in claves]


def marcar_en_ticket(sesion: Session, negocio: Negocio, resumen: ResumenDiario, ticket: str) -> int:
    """Anota el ticket en las boletas que viajaron en el resumen."""
    filas = _boletas_del_resumen(sesion, negocio, resumen)
    for fila in filas:
        fila.resumen_ticket = ticket
        sesion.add(fila)
    return len(filas)


def confirmar_resumen(sesion: Session, negocio: Negocio, ticket: str, identificador: str) -> int:
    """SUNAT aceptó el resumen: las boletas quedan informadas.

    Las que estaban pendientes pasan a aceptadas: SUNAT ya las tiene por el
    resumen. Si siguieran pendientes, el reintento las mandaría otra vez una
    por una y, pasado el plazo del envío individual, un rechazo de ese
    reenvío las dejaría "rechazadas" estando informadas (auditoría, AUD-03).
    """
    filas = sesion.scalars(
        select(ComprobanteEmitido).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.resumen_ticket == ticket,
        )
    ).all()
    for fila in filas:
        fila.resumen_diario = identificador[:20]
        if fila.estado == EstadoComprobante.PENDIENTE.value:
            fila.estado = EstadoComprobante.ACEPTADO.value
            fila.codigo_sunat = "0"
            fila.descripcion_sunat = f"Informada en el resumen diario {identificador[:20]}"
        sesion.add(fila)
    return len(filas)


def liberar_ticket(sesion: Session, negocio: Negocio, ticket: str) -> int:
    """SUNAT rechazó el resumen: las boletas vuelven a estar sin informar.

    Se borra el ticket a propósito. Dejarlo puesto apagaría la alerta de
    "boletas sin informar" con un resumen que SUNAT no aceptó, que es
    exactamente el error que el panel existe para evitar.
    """
    filas = sesion.scalars(
        select(ComprobanteEmitido).where(
            ComprobanteEmitido.negocio_id == negocio.id,
            ComprobanteEmitido.resumen_ticket == ticket,
        )
    ).all()
    for fila in filas:
        fila.resumen_ticket = None
        sesion.add(fila)
    return len(filas)


__all__ = [
    "ComprobanteEmitido",
    "EventoDeComprobante",
    "anotar_constancia",
    "confirmar_resumen",
    "historial_de",
    "liberar_ticket",
    "marcar_en_ticket",
    "marcar_rechazado",
    "registrar",
]
