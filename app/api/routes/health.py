from fastapi import APIRouter, Request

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
    return base
