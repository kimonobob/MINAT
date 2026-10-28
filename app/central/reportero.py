"""Lo que manda cada instalación hacia el central, sola, cada tantos minutos.

Va **hacia afuera** a propósito. La alternativa —que el central entre a
cada local— obligaría a abrir un puerto en el router de cada negocio y a
exponer a internet una máquina que tiene certificados adentro. Con veinte
locales eso es veinte configuraciones que se rompen cuando el dueño cambia
de módem.

Saliendo, no hace falta tocar nada: el local llama, como llama a SUNAT.

Tres cosas que este módulo tiene que cumplir sí o sí:

1. **No estorbar.** Si el central está caído, el local sigue cobrando y
   emitiendo como si nada. Un fallo acá se anota y se reintenta luego.
2. **No pesar.** Un parte cada diez minutos, con un resumen de unos pocos
   kilobytes.
3. **No filtrar.** Manda lo que arma `parte.py` y nada más.
"""

from __future__ import annotations

import asyncio
import contextlib

import httpx

from app.central.parte import armar_parte
from app.core import turno
from app.core.config import settings
from app.core.database import SesionLocal
from app.core.registro import obtener

# Cuánto espera antes del primer parte. Da tiempo a que el servicio termine
# de levantar y evita que un reinicio en bucle inunde el central.
ESPERA_INICIAL = 20

TIEMPO_LIMITE = 15.0

registro = obtener("central")


def configurado() -> bool:
    return bool(settings.MINAT_CENTRAL_URL and settings.MINAT_CENTRAL_LLAVE)


async def enviar_parte(cliente: httpx.AsyncClient | None = None) -> bool:
    """Arma el parte y lo manda. Devuelve si llegó.

    Nunca levanta excepción: quien la llama es una tarea de fondo, y una
    excepción suelta ahí mata el bucle en silencio — que es la peor forma
    de quedarse sin monitoreo, porque parece que todo está bien.
    """
    if not configurado():
        return False

    sesion = SesionLocal()
    try:
        parte = armar_parte(sesion)
    except Exception:  # pragma: no cover - la base es local y estable
        registro.exception("No se pudo armar el parte para el central")
        return False
    finally:
        sesion.close()

    url = settings.MINAT_CENTRAL_URL.rstrip("/") + "/api/v1/central/reporte"
    cabeceras = {"Authorization": f"Bearer {settings.MINAT_CENTRAL_LLAVE}"}
    try:
        if cliente is not None:
            respuesta = await cliente.post(url, json=parte, headers=cabeceras)
        else:
            async with httpx.AsyncClient(timeout=TIEMPO_LIMITE) as propio:
                respuesta = await propio.post(url, json=parte, headers=cabeceras)
        if respuesta.status_code >= 400:
            registro.warning("El central respondió %s al parte", respuesta.status_code)
            return False
        return True
    except (httpx.HTTPError, OSError) as error:
        # Sin internet o central apagado. Se reintenta en el próximo turno.
        registro.warning("No se pudo reportar al central: %s", error)
        return False


async def reportar_cada_tanto() -> None:
    """El bucle. Vive mientras viva el servicio."""
    await asyncio.sleep(ESPERA_INICIAL)
    espera = max(1, settings.MINAT_CENTRAL_MINUTOS) * 60
    async with httpx.AsyncClient(timeout=TIEMPO_LIMITE) as cliente:
        while True:
            # Un parte por instalación, no uno por proceso (app/core/turno.py).
            if turno.es_mio("reportero"):
                await enviar_parte(cliente)
            await asyncio.sleep(espera)


def _ensanchar_el_pool() -> None:
    """Sube cuántas peticiones se atienden a la vez.

    Las rutas de MINAT son sincrónicas, así que cada una ocupa un hilo del
    pool que Starlette trae con 40. Una emisión pasa casi todo su tiempo
    **esperando a SUNAT** —dormida, no calculando—, de modo que subir el
    número cuesta muy poco y corre un techo que con veinte locales se
    alcanza de verdad: cuarenta envíos lentos dejan al resto en cola.

    Va acá y no en `create_app` porque el limitador solo existe dentro del
    bucle de eventos, y la aplicación se construye antes de que exista.

    No confundir con la solución de fondo, que es sacar la emisión del
    ciclo de la petición y meterla en una cola de trabajos. Esto compra
    tiempo; no lo reemplaza.
    """
    try:
        import anyio.to_thread

        anyio.to_thread.current_default_thread_limiter().total_tokens = settings.APP_HILOS
        registro.info("Pool de hilos en %s", settings.APP_HILOS)
    except (ImportError, RuntimeError) as error:  # pragma: no cover - depende del bucle
        registro.warning("No se pudo ajustar el pool de hilos: %s", error)


@contextlib.asynccontextmanager
async def durante_el_servicio(_aplicacion):
    """Arranca el reportero con la aplicación y lo apaga con ella.

    Si no hay central configurado no se crea ninguna tarea: una instalación
    suelta —o la de desarrollo— no tiene a quién reportarle.
    """
    _ensanchar_el_pool()

    tarea = None
    if configurado():
        tarea = asyncio.create_task(reportar_cada_tanto())
    try:
        yield
    finally:
        if tarea is not None:
            tarea.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await tarea


__all__ = ["configurado", "durante_el_servicio", "enviar_parte", "reportar_cada_tanto"]
