from fastapi import FastAPI

from app.api.routes.health import router as health_router
from app.api.routes.panel import router as panel_router
from app.api.routes.tributacion import router as tributacion_router
from app.core.config import settings
from app.core.database import crear_tablas


def create_app() -> FastAPI:
    crear_tablas()

    application = FastAPI(
        title="MINAT API",
        description=settings.APP_DESCRIPTION,
        version=settings.APP_VERSION,
        debug=settings.APP_DEBUG,
    )

    @application.get("/", tags=["General"])
    def root() -> dict:
        return {
            "name": settings.APP_NAME,
            "description": settings.APP_DESCRIPTION,
            "version": settings.APP_VERSION,
        }

    application.include_router(health_router, prefix="/api/v1")
    application.include_router(tributacion_router, prefix="/api/v1")
    application.include_router(panel_router, prefix="/api/v1")

    return application


app = create_app()
