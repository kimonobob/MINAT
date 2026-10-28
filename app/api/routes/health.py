from fastapi import APIRouter, HTTPException, Request, Response, status

from app.core import tls_local
from app.core.config import settings
from app.core.red import direcciones

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check() -> dict:
    return {"status": "ok", "service": "MINAT API"}


@router.get("/red")
def red(peticion: Request) -> dict:
    """Cómo conectar los demás equipos del local a esta instalación.

    No devuelve nada secreto —solo la dirección de red, que cualquiera en el
    mismo wifi ya puede ver— así que no pide llave. Sirve para que la app de
    escritorio muestre «en las tablets, abre esto», y para armar los enlaces
    a la caja y al POS sin que nadie tenga que teclear una IP a mano.
    """
    # El puerto real por el que entró la petición: es el que están usando.
    puerto = peticion.url.port or (443 if peticion.url.scheme == "https" else 80)
    base = direcciones(puerto)
    raiz = base["la_red"] or base["este_equipo"]
    base["enlaces"] = {
        "consola": f"{raiz}/consola/",
        "caja": f"{raiz}/caja/",
        "local": f"{raiz}/local/",
    }
    if base["red_local"]:
        base["enlaces"]["confianza"] = f"{raiz}/api/v1/red/confianza.crt"
    return base


@router.get("/red/confianza.crt")
def confianza() -> Response:
    """La autoridad propia de esta instalación, para instalarla en las tablets.

    Es un certificado público: no da acceso a nada, solo le dice a la tablet
    que el HTTPS de este equipo es de verdad este equipo. Se instala una vez
    por tablet; sin eso el navegador avisa que la conexión no es privada.
    """
    pem = tls_local.certificado_de_la_autoridad()
    if not settings.MINAT_RED_LOCAL or pem is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Esta instalación no sirve a la red del local (MINAT_RED_LOCAL).",
        )
    return Response(
        content=pem,
        media_type="application/x-x509-ca-cert",
        headers={"Content-Disposition": 'attachment; filename="MINAT-local.crt"'},
    )
