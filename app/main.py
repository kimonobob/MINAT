import contextlib
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes.central import router as central_router
from app.api.routes.health import router as health_router
from app.api.routes.maestro import router as maestro_router
from app.api.routes.panel import router as panel_router
from app.api.routes.salon import router as salon_router
from app.api.routes.sesion import router as sesion_router
from app.api.routes.tributacion import router as tributacion_router
from app.central.reportero import durante_el_servicio
from app.core.config import settings
from app.core.database import crear_tablas
from app.core.red import es_este_equipo
from app.core.registro import configurar, obtener
from app.core.respaldo import respaldando
from app.tributacion.reintento import reintentando_pendientes

# Direcciones de red privada: 127.x, localhost, 10.x, 192.168.x y 172.16-31.x.
# Es donde vive el sistema de un local; nada de esto es alcanzable desde
# internet.
_RED_LOCAL = (
    r"^https?://("
    r"localhost"
    r"|127(\.\d{1,3}){3}"
    r"|10(\.\d{1,3}){3}"
    r"|192\.168(\.\d{1,3}){2}"
    r"|172\.(1[6-9]|2\d|3[01])(\.\d{1,3}){2}"
    r")(:\d+)?$"
)


def _permitir_al_local(application: FastAPI) -> None:
    """Deja que el sistema del local llame a la API desde el navegador.

    El POS del negocio es otra página, en otro puerto: para el navegador es un
    tercero, y sin esto ni siquiera llega a mandar la llave —el preflight
    muere antes—. Con esto puede emitir desde su propia caja.

    No se habilita `allow_credentials`: MINAT autentica con la cabecera
    `Authorization`, no con cookies. Sin cookies de por medio, una página
    cualquiera que apunte acá no tiene con qué autenticarse, aunque el
    navegador la deje hablar.
    """
    origenes = settings.origenes
    regex = _RED_LOCAL if settings.MINAT_ORIGENES_RED_LOCAL else None
    if not origenes and regex is None:
        return
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origenes,
        allow_origin_regex=regex,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
    )


def _solo_https_desde_la_red(application: FastAPI) -> None:
    """Fuera de desarrollo, HTTP plano solo para este mismo equipo.

    Desde otro equipo, por HTTP, la contraseña, la cookie de sesión y la
    llave de la caja viajarían en claro por el wifi del local. Esa puerta ya
    no se abre (app/core/servidor.py), y esto la cierra aunque alguien la
    abra a mano: la red del local entra por HTTPS, y un servidor público
    detrás de su proxy (APP_PROXY) llega con el esquema que el proxy declara.
    """
    if settings.es_desarrollo:
        return

    @application.middleware("http")
    async def _cerrar_http_de_la_red(peticion: Request, siguiente):
        cliente = peticion.client.host if peticion.client else None
        if peticion.url.scheme == "https" or es_este_equipo(cliente):
            return await siguiente(peticion)
        return JSONResponse(
            status_code=403,
            content={
                "detail": (
                    "Desde otro equipo, MINAT se abre por HTTPS: "
                    f"https://<la IP de este equipo>:{settings.MINAT_PUERTO_RED}. "
                    "Por HTTP la contraseña viajaría en claro por la red."
                )
            },
        )


registro = obtener("arranque")


@contextlib.asynccontextmanager
async def _durante_el_servicio(aplicacion: FastAPI):
    """Lo que vive mientras vive el servicio: el reportero, el reintento y el respaldo."""
    async with durante_el_servicio(aplicacion), reintentando_pendientes(), respaldando():
        yield


def create_app() -> FastAPI:
    configurar()
    crear_tablas()

    application = FastAPI(
        title="MINAT API",
        description=settings.APP_DESCRIPTION,
        version=settings.APP_VERSION,
        debug=settings.debug_efectivo,
        # La documentación interactiva describe entera la superficie del
        # API, incluidos el panel maestro y el central. Autenticar sigue
        # siendo obligatorio, pero en un servidor público es un mapa
        # gratis: se sirve solo en desarrollo.
        docs_url="/docs" if settings.es_desarrollo else None,
        redoc_url="/redoc" if settings.es_desarrollo else None,
        openapi_url="/openapi.json" if settings.es_desarrollo else None,
        # El reportero, el reintento de pendientes y la foto de la base viven
        # mientras viva el servicio: arrancan con él y se apagan con él.
        lifespan=_durante_el_servicio,
    )

    @application.get("/", tags=["General"])
    def root() -> dict:
        return {
            "name": settings.APP_NAME,
            "description": settings.APP_DESCRIPTION,
            "version": settings.APP_VERSION,
        }

    _permitir_al_local(application)
    _solo_https_desde_la_red(application)
    _cabeceras_de_seguridad(application)

    application.include_router(sesion_router, prefix="/api/v1")
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(tributacion_router, prefix="/api/v1")
    application.include_router(panel_router, prefix="/api/v1")
    application.include_router(maestro_router, prefix="/api/v1")
    application.include_router(central_router, prefix="/api/v1")
    application.include_router(salon_router, prefix="/api/v1")

    # La consola se sirve desde el mismo origen que la API a propósito: así
    # el navegador no necesita CORS y la llave de administración nunca viaja
    # a un tercero. La página no lleva la llave dentro; la pide y la guarda
    # en el navegador de quien opera.
    web = Path(__file__).parent / "web"
    for nombre in ("consola", "caja", "central", "marca"):
        carpeta = web / nombre
        if carpeta.is_dir():
            application.mount(f"/{nombre}", StaticFiles(directory=carpeta, html=True), name=nombre)

    _montar_el_pos_del_local(application)

    return application


# Las que no rompen nada y cierran algo concreto (auditoría, AUD-06). Una CSP
# que limite los scripts rompería la consola, que vive de scripts y estilos
# en línea; esta solo prohíbe incrustarla en otra página, los plugins y que
# un <base> o un formulario la manden a otro sitio.
CABECERAS_DE_SEGURIDAD = {
    "Content-Security-Policy": (
        "frame-ancestors 'self'; object-src 'none'; base-uri 'self'; form-action 'self'"
    ),
    "X-Frame-Options": "SAMEORIGIN",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def _cabeceras_de_seguridad(application: FastAPI) -> None:
    @application.middleware("http")
    async def poner_cabeceras(peticion, siguiente):
        respuesta = await siguiente(peticion)
        for nombre, valor in CABECERAS_DE_SEGURIDAD.items():
            respuesta.headers.setdefault(nombre, valor)
        # Solo por HTTPS: en http://127.0.0.1 el navegador la ignora igual.
        if peticion.url.scheme == "https":
            respuesta.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return respuesta


def _montar_el_pos_del_local(application: FastAPI) -> None:
    """Sirve el sistema del local desde MINAT, si hay uno configurado.

    Queda en `/local` y comparte origen con la API, que es lo que hace que
    su caja pueda emitir sin CORS y sin que haya que decirle en qué
    dirección vive MINAT.

    No se copia nada: se sirve la carpeta que indique `MINAT_POS_RUTA`. El
    sistema del local sigue siendo su propio proyecto, con su repositorio;
    MINAT solo le presta la puerta.
    """
    if not settings.MINAT_POS_RUTA:
        return
    carpeta = Path(settings.MINAT_POS_RUTA).expanduser()
    if not carpeta.is_dir():
        # Un POS mal configurado no puede tumbar la facturación de nadie:
        # se avisa y MINAT sigue sirviendo su API igual.
        registro.warning("MINAT_POS_RUTA no es una carpeta: %s", carpeta)
        return
    application.mount("/local", SinOcultos(directory=carpeta, html=True), name="local")


class SinOcultos(StaticFiles):
    """Archivos estáticos sin nada que empiece con punto (.git, .env, ...).

    Una instalación vieja pudo copiar el POS con su repositorio adentro; así
    no sale aunque esté en el disco.
    """

    async def get_response(self, path: str, scope):  # type: ignore[override]
        partes = path.replace("\\", "/").split("/")
        if any(p.startswith(".") and p not in ("", ".") for p in partes):
            from starlette.exceptions import HTTPException as ErrorDeStarlette

            raise ErrorDeStarlette(status_code=404)
        return await super().get_response(path, scope)


app = create_app()
