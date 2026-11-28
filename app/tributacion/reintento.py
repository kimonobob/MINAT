"""Lo que se hace con un comprobante que no llegó a SUNAT.

Cuando el envío se cae (se cortó internet, SUNAT no contestó), el
comprobante ya existe: se le entregó al cliente y gastó su número. Queda
*pendiente*. Esto es lo que lo saca de ahí.

El orden importa, y es el motivo de que esto sea un módulo y no un botón
que vuelve a llamar a `sendBill`:

1. **Primero se pregunta.** A veces SUNAT sí recibió el comprobante y lo que
   se perdió fue la respuesta. Reenviarlo a ciegas no lo duplica (SUNAT
   contesta 1033, "registrado previamente"), pero tampoco devuelve la
   constancia. Preguntando (`getStatusCdr`) se recupera el CDR de verdad.
   Ese servicio solo existe en producción; en beta se salta este paso.
2. **Si no lo tiene, se reenvía el MISMO archivo.** Los bytes que se
   guardaron antes del primer envío, con el mismo número. Ni se vuelve a
   firmar ni se vuelve a numerar: es el mismo comprobante, que todavía no
   llegó.
3. **Lo que conteste SUNAT se distingue con cuidado.** Un rechazo de verdad
   deja el comprobante rechazado; una excepción de SUNAT (su sistema no
   pudo procesarlo) o un 1033 lo dejan pendiente, porque ninguna de las dos
   dice que el comprobante esté mal.

Corre de dos formas: a pedido (un botón en la consola, o la caja) y solo,
cada `MINAT_REINTENTO_MINUTOS`, mientras el servicio esté arriba. Las dos
comparten un candado por negocio para no mandar el mismo archivo dos veces
a la vez.

No pasa por la licencia a propósito. Reintentar no emite nada nuevo:
informa algo que ya se emitió. Bloquearlo por un cobro vencido dejaría al
dueño del negocio en infracción por algo que es asunto nuestro.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import turno
from app.core.config import settings
from app.core.database import SesionLocal
from app.core.registro import obtener
from app.negocios.comprobantes import ComprobanteEmitido, anotar_constancia, marcar_rechazado
from app.negocios.modelos import Negocio
from app.tributacion.almacen import guardar_cdr
from app.tributacion.domain.tiempo import ahora_peru_naive
from app.tributacion.emision import conexion
from app.tributacion.sunat.cdr import (
    ErrorDeCDR,
    EstadoComprobante,
    discrepancia_de_comprobante,
    es_de_credenciales,
    fallo_definitivo,
    leer_cdr,
    requiere_revision,
)
from app.tributacion.sunat.cliente_soap import (
    Credenciales,
    ErrorDeEnvio,
    RechazoSunat,
    cliente_para,
)
from app.tributacion.sunat.empaquetado import (
    ErrorDeEmpaquetado,
    extraer_xml,
    nombre_zip,
    reempaquetar,
)

registro = obtener("reintento")

# "El comprobante fue registrado previamente con otros datos". Al reenviar
# el mismo archivo, es la forma en que SUNAT dice que la primera vez sí
# llegó: el número es nuestro y no se repite, así que no hay "otros datos".
YA_REGISTRADO = "1033"

# Cuánto espera el reintento automático antes de su primer turno. Da tiempo
# a que el servicio termine de levantar.
ESPERA_INICIAL = 30


class ReintentoEnCurso(Exception):
    """Ya hay un reintento corriendo para este negocio."""


@dataclass(frozen=True)
class Resultado:
    """Qué pasó con un comprobante al reintentarlo."""

    comprobante: str
    estado: str
    # Dejó de estar pendiente: SUNAT lo aceptó o lo rechazó de verdad.
    resuelto: bool
    # Cómo se resolvió: "consulta" (SUNAT ya lo tenía), "reenvio" o "nada".
    como: str
    detalle: str
    # No hubo forma de hablar con SUNAT. Con esto se corta la ronda: si el
    # primero no llegó, los demás tampoco, y cada uno costaría una espera.
    sin_conexion: bool = False

    def como_dict(self) -> dict:
        return {
            "comprobante": self.comprobante,
            "estado": self.estado,
            "resuelto": self.resuelto,
            "como": self.como,
            "detalle": self.detalle,
        }


# --- un comprobante --------------------------------------------------------


def reintentar_uno(
    negocio: Negocio,
    fila: ComprobanteEmitido,
    credenciales: Credenciales,
    url: str,
) -> Resultado:
    """Pregunta, y si SUNAT no lo tiene, reenvía. Deja la fila al día sin guardarla."""
    if settings.SUNAT_ENV.strip().lower() == "produccion":
        rescatado = _preguntar(negocio, fila, credenciales)
        if rescatado is not None:
            return rescatado

    if fila.codigo_sunat == YA_REGISTRADO:
        # Ya se reenvió una vez y SUNAT dijo que lo tenía. Reenviarlo de
        # nuevo daría el mismo 1033 cada pocos minutos, para siempre: lo
        # que falta es su constancia, y esa solo la da la consulta.
        return _sigue(fila, "SUNAT ya lo tiene registrado; falta que entregue su constancia.")
    return _reenviar(negocio, fila, credenciales, url)


def _preguntar(
    negocio: Negocio, fila: ComprobanteEmitido, credenciales: Credenciales
) -> Resultado | None:
    """La constancia, si SUNAT ya la tiene. None si no la tiene o no contestó.

    Que la consulta falle no es grave: el reenvío que viene después es
    seguro igual, porque si SUNAT lo tenía contesta 1033 en vez de
    registrarlo dos veces.
    """
    try:
        respuesta = cliente_para(credenciales, settings.SUNAT_CONSULTA_URL).consultar_cdr(
            fila.tipo, fila.serie, fila.numero
        )
    except (ErrorDeEnvio, RechazoSunat) as error:
        registro.warning("No se pudo consultar el CDR de %s: %s", fila.numeracion, error)
        return None
    if respuesta.contenido_zip is None:
        return None
    paquete = f"R-{negocio.ruc}-{fila.tipo}-{fila.numeracion}.zip"
    return _aplicar(negocio, fila, paquete, respuesta.contenido_zip, como="consulta")


def _reenviar(
    negocio: Negocio, fila: ComprobanteEmitido, credenciales: Credenciales, url: str
) -> Resultado:
    ruta = Path(fila.xml_archivo) if fila.xml_archivo else None
    if ruta is None or not ruta.is_file():
        return _sigue(fila, "No está el XML firmado en este equipo: no hay qué reenviar.")

    paquete = reempaquetar(ruta.name, ruta.read_bytes())
    try:
        respuesta = cliente_para(credenciales, url).enviar_comprobante(
            nombre_zip(ruta.name), paquete
        )
    except ErrorDeEnvio as error:
        return _sigue(fila, f"SUNAT sigue sin responder: {error}", sin_conexion=True)
    except RechazoSunat as rechazo:
        return _fallo(fila, rechazo)
    return _aplicar(negocio, fila, respuesta.nombre_zip, respuesta.contenido_zip, como="reenvio")


def _aplicar(
    negocio: Negocio, fila: ComprobanteEmitido, paquete: str, contenido: bytes, como: str
) -> Resultado:
    """Lee la constancia, comprueba que sea de ESTE comprobante y la anota."""
    try:
        nombre_xml, cdr = extraer_xml(contenido)
        constancia = leer_cdr(cdr)
        constancia.estado  # noqa: B018 - un código fuera de rango revienta acá, no después
    except (ErrorDeEmpaquetado, ErrorDeCDR) as error:
        return _sigue(fila, f"SUNAT devolvió una constancia que no se puede leer: {error}")

    motivo = discrepancia_de_comprobante(
        constancia,
        nombre_xml,
        ruc=negocio.ruc,
        tipo=fila.tipo,
        serie=fila.serie,
        numero=fila.numero,
    )
    if motivo:
        # No debería pasar nunca. Si pasa, anotarla sería dar por informado
        # un comprobante con la constancia de otro.
        registro.error("La constancia recibida para %s %s", fila.numeracion, motivo)
        return _sigue(
            fila, f"La constancia que devolvió SUNAT no es de {fila.numeracion}: {motivo}."
        )

    destino = guardar_cdr(paquete, contenido, negocio)
    anotar_constancia(fila, constancia, str(destino))
    return Resultado(
        comprobante=fila.numeracion,
        estado=fila.estado,
        resuelto=True,
        como=como,
        detalle=constancia.resumen(),
    )


def _fallo(fila: ComprobanteEmitido, rechazo: RechazoSunat) -> Resultado:
    """SUNAT contestó con un SOAP Fault. No todos significan "está mal"."""
    fila.codigo_sunat = rechazo.codigo
    fila.descripcion_sunat = rechazo.mensaje[:500]

    if rechazo.codigo == YA_REGISTRADO:
        return _sigue(fila, "SUNAT ya lo tiene registrado; falta que entregue su constancia.")

    if requiere_revision(rechazo.codigo):
        # Sigue sin informar, pero reenviarlo solo no lo arregla: el
        # reintento automático lo deja quieto (`_listos_para_reintentar`).
        return _sigue(
            fila,
            f"SUNAT no lo recibe así [{rechazo.codigo}]: {rechazo.mensaje}. "
            "No se reintenta solo: hay que corregirlo y apretar Reintentar.",
        )

    if not fallo_definitivo(rechazo.codigo):
        # Una excepción de SUNAT (0100-0999) es su sistema que no pudo, no
        # el comprobante: el manual dice que el documento "no fue
        # informado", no que esté mal. Se vuelve a intentar.
        return _sigue(
            fila, f"SUNAT no pudo procesarlo todavía [{rechazo.codigo}]: {rechazo.mensaje}"
        )

    marcar_rechazado(fila, rechazo.codigo, rechazo.mensaje)
    return Resultado(
        comprobante=fila.numeracion,
        estado=fila.estado,
        resuelto=True,
        como="reenvio",
        detalle=str(rechazo),
    )


def _sigue(fila: ComprobanteEmitido, detalle: str, *, sin_conexion: bool = False) -> Resultado:
    return Resultado(
        comprobante=fila.numeracion,
        estado=fila.estado,
        resuelto=False,
        como="nada",
        detalle=detalle,
        sin_conexion=sin_conexion,
    )


# --- todos los de un negocio -----------------------------------------------


_candados: dict[int, threading.Lock] = {}
_guarda = threading.Lock()


@contextlib.contextmanager
def _turno_del(negocio: Negocio) -> Iterator[None]:
    """Uno a la vez por negocio: el botón y el reintento automático no se pisan.

    Sin esto, apretar el botón mientras corre la ronda automática mandaría el
    mismo archivo dos veces. SUNAT no lo duplicaría, pero el segundo volvería
    con un 1033 que deja el comprobante esperando una constancia que el
    primero ya trajo.
    """
    with _guarda:
        candado = _candados.setdefault(negocio.id, threading.Lock())
    if not candado.acquire(blocking=False):
        raise ReintentoEnCurso(
            "Ya se están reintentando los pendientes de este negocio. Espera un momento."
        )
    try:
        yield
    finally:
        candado.release()


def pendientes_de(sesion: Session, negocio: Negocio) -> list[ComprobanteEmitido]:
    """Los comprobantes que no llegaron a SUNAT, del más antiguo al más nuevo."""
    return list(
        sesion.scalars(
            select(ComprobanteEmitido)
            .where(
                ComprobanteEmitido.negocio_id == negocio.id,
                ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
            )
            .order_by(ComprobanteEmitido.fecha_emision, ComprobanteEmitido.id)
        )
    )


def margen_en_vuelo() -> timedelta:
    """Cuánto tiene que tener un pendiente para que el reintento lo toque.

    La emisión escribe la fila como pendiente ANTES de mandar a SUNAT, así
    que durante la espera (hasta SUNAT_ESPERA segundos) hay pendientes que
    en realidad están en vuelo. Si el reintento agarrara uno de esos, el
    mismo archivo saldría dos veces: una de las dos volvería con 1033 y
    podría pisar la constancia que trajo la otra. Con este margen, el
    reintento solo toca lo que ya nadie está esperando.
    """
    return timedelta(seconds=max(60.0, 3 * settings.SUNAT_ESPERA))


def _listos_para_reintentar(
    sesion: Session, negocio: Negocio, *, a_pedido: bool
) -> list[ComprobanteEmitido]:
    """Los que ya nadie está esperando. Los que esperan revisión, solo a pedido:
    quien aprieta Reintentar es quien dice que ya se corrigió.

    Una boleta que ya viaja en un resumen no se manda sola: SUNAT la recibe
    por el resumen, y mandarla por los dos lados es el doble informe que la
    norma no contempla (auditoría, AUD-03).
    """
    limite = ahora_peru_naive() - margen_en_vuelo()
    return [
        fila
        for fila in pendientes_de(sesion, negocio)
        if fila.emitido_en <= limite
        and not fila.resumen_ticket
        and not fila.resumen_diario
        and (a_pedido or not requiere_revision(fila.codigo_sunat))
    ]


def reintentar_pendientes(
    sesion: Session, negocio: Negocio, *, a_pedido: bool = False
) -> list[Resultado]:
    """Reintenta los pendientes del negocio y guarda cada resultado al momento.

    Se guarda uno por uno, no al final: si a la mitad se va la luz, lo que
    ya se resolvió no vuelve a quedar pendiente. `a_pedido` es la consola o
    la caja: incluye los que esperan revisión.

    Levanta `ReintentoEnCurso` si ya hay otro corriendo, y la HTTPException
    de `conexion` si el negocio no tiene con qué hablar con SUNAT.
    """
    with _turno_del(negocio):
        filas = _listos_para_reintentar(sesion, negocio, a_pedido=a_pedido)
        if not filas:
            return []
        credenciales, url = conexion(negocio)

        resultados = []
        for fila in filas:
            resultado = reintentar_uno(negocio, fila, credenciales, url)
            sesion.add(fila)
            sesion.commit()
            resultados.append(resultado)
            if resultado.sin_conexion:
                break
            if not resultado.resuelto and es_de_credenciales(fila.codigo_sunat):
                # SUNAT no acepta al usuario SOL: los demás saldrían con el
                # mismo usuario, y cada intento fallido acerca el bloqueo.
                break
        return resultados


def informe(sesion: Session, negocio: Negocio, resultados: list[Resultado]) -> dict:
    """La respuesta de los endpoints: qué se intentó y cuántos siguen pendientes.

    `siguen_pendientes` se cuenta de nuevo en la base y no a partir de los
    resultados: si la ronda se cortó por falta de conexión, los que no se
    llegaron a intentar también siguen ahí.
    """
    return {
        "negocio": negocio.ruc,
        "intentados": len(resultados),
        "resueltos": sum(1 for r in resultados if r.resuelto),
        "siguen_pendientes": len(pendientes_de(sesion, negocio)),
        "resultados": [r.como_dict() for r in resultados],
    }


# --- solo, cada tantos minutos ---------------------------------------------


def reintentar_todos(sesion: Session) -> int:
    """Una ronda para todos los negocios activos que tengan pendientes.

    Devuelve cuántos comprobantes se resolvieron. Nunca levanta excepción
    por un negocio: que uno no tenga clave SOL no frena a los demás.
    """
    negocios = sesion.scalars(
        select(Negocio)
        .join(ComprobanteEmitido, ComprobanteEmitido.negocio_id == Negocio.id)
        .where(
            Negocio.activo.is_(True),
            ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
        )
        .distinct()
    ).all()

    resueltos = 0
    for negocio in negocios:
        try:
            resultados = reintentar_pendientes(sesion, negocio)
        except ReintentoEnCurso:
            continue
        except HTTPException as error:
            registro.warning("No se reintentan los pendientes de %s: %s", negocio.ruc, error.detail)
            continue
        resueltos += sum(1 for r in resultados if r.resuelto)
        if resultados and resultados[-1].sin_conexion:
            # SUNAT no contesta. Los demás negocios saldrían por la misma
            # conexión: se intenta en la próxima ronda.
            break
    if resueltos:
        registro.info("El reintento automático resolvió %s comprobante(s)", resueltos)
    return resueltos


def _una_ronda() -> None:
    sesion = SesionLocal()
    try:
        reintentar_todos(sesion)
    finally:
        sesion.close()


async def reintentar_cada_tanto() -> None:
    """El bucle. Vive mientras viva el servicio.

    Una ronda que revienta se anota y no mata el bucle: una excepción suelta
    en una tarea de fondo la apaga en silencio, y los pendientes volverían a
    quedarse donde están sin que nadie se entere.
    """
    await asyncio.sleep(ESPERA_INICIAL)
    espera = settings.MINAT_REINTENTO_MINUTOS * 60
    while True:
        try:
            # Con varios procesos, el reintento corre en uno solo: dos que
            # reenvían el mismo pendiente a la vez se pisan (app/core/turno.py).
            if turno.es_mio("reintento"):
                await asyncio.to_thread(_una_ronda)
        except Exception:  # pragma: no cover - es la red de seguridad del bucle
            registro.exception("Falló una ronda del reintento automático")
        await asyncio.sleep(espera)


@contextlib.asynccontextmanager
async def reintentando_pendientes():
    """Arranca el reintento automático con el servicio y lo apaga con él."""
    tarea = None
    if settings.MINAT_REINTENTO_MINUTOS > 0:
        tarea = asyncio.create_task(reintentar_cada_tanto())
    try:
        yield
    finally:
        if tarea is not None:
            tarea.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await tarea


__all__ = [
    "YA_REGISTRADO",
    "ReintentoEnCurso",
    "Resultado",
    "informe",
    "pendientes_de",
    "reintentando_pendientes",
    "reintentar_pendientes",
    "reintentar_todos",
    "reintentar_uno",
]
