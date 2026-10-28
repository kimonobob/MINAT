"""El salón del local para el POS: enlazar el equipo, el estado y quién está.

Lo usan la caja, el mozo y la cocina en lugar de Supabase (ver
`app/negocios/salon.py`). Cada equipo se identifica con su llave propia en
`Authorization: Equipo <llave>`, que no sirve para emitir ni para la consola.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencias import Sesion
from app.negocios import salon
from app.negocios.modelos import Negocio

router = APIRouter(prefix="/salon", tags=["Salón del local"])

# Probar códigos al azar: 32^8 combinaciones que vencen en 15 minutos ya lo
# hacen inútil, y esto lo frena del todo.
INTENTOS_POR_VENTANA = 10
VENTANA_SEGUNDOS = 600
_fallidos: dict[str, deque[float]] = defaultdict(deque)
_guarda = threading.Lock()


def _anotar_fallo(origen: str) -> None:
    with _guarda:
        _fallidos[origen].append(time.monotonic())


def _trabado(origen: str) -> bool:
    with _guarda:
        cola = _fallidos[origen]
        limite = time.monotonic() - VENTANA_SEGUNDOS
        while cola and cola[0] < limite:
            cola.popleft()
        return len(cola) >= INTENTOS_POR_VENTANA


def _sin_permiso(detalle: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detalle,
        headers={"WWW-Authenticate": "Equipo"},
    )


def equipo_actual(
    sesion: Sesion, authorization: Annotated[str | None, Header()] = None
) -> salon.EquipoDelLocal:
    esquema, _, llave = (authorization or "").partition(" ")
    if esquema.lower() != "equipo" or not llave.strip():
        raise _sin_permiso("Este equipo no está enlazado. Enlázalo con un código de la consola.")
    equipo = salon.equipo_de_llave(sesion, llave)
    if equipo is None:
        raise _sin_permiso("Este equipo ya no tiene permiso. Enlázalo de nuevo desde la consola.")
    return equipo


EquipoActual = Annotated[salon.EquipoDelLocal, Depends(equipo_actual)]


def _no_se_pudo(error: salon.ErrorDeSalon) -> HTTPException:
    tamano = "pesa demasiado" in str(error)
    return HTTPException(
        status_code=(
            status.HTTP_413_CONTENT_TOO_LARGE if tamano else status.HTTP_422_UNPROCESSABLE_CONTENT
        ),
        detail=str(error),
    )


class Enlace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codigo: str = Field(min_length=1, max_length=20)


@router.post("/enlazar", status_code=status.HTTP_201_CREATED)
def enlazar(datos: Enlace, sesion: Sesion, peticion: Request) -> dict:
    """Cambia el código de la consola por la llave de este equipo (una sola vez)."""
    origen = peticion.client.host if peticion.client else "?"
    if _trabado(origen):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Demasiados códigos equivocados. Espera unos minutos y pide uno nuevo.",
        )
    try:
        equipo, llave = salon.enlazar(sesion, datos.codigo)
    except salon.ErrorDeSalon as error:
        _anotar_fallo(origen)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    negocio = sesion.get(Negocio, equipo.negocio_id)
    return {
        "llave": llave,
        "equipo": {"id": equipo.id, "nombre": equipo.nombre},
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.nombre_comercial or negocio.razon_social},
    }


@router.get("/yo")
def yo(equipo: EquipoActual, sesion: Sesion) -> dict:
    """Para la portada: si la conexión anda y de qué negocio es este equipo."""
    negocio = sesion.get(Negocio, equipo.negocio_id)
    return {
        "equipo": {"id": equipo.id, "nombre": equipo.nombre},
        "negocio": {"ruc": negocio.ruc, "nombre": negocio.nombre_comercial or negocio.razon_social},
    }


@router.get("/estado/{sede}/rev")
def revision(sede: str, equipo: EquipoActual, sesion: Sesion) -> dict:
    try:
        return {"rev": salon.revision(sesion, equipo, sede)}
    except salon.ErrorDeSalon as error:
        raise _no_se_pudo(error) from error


@router.get("/estado/{sede}")
def traer(sede: str, equipo: EquipoActual, sesion: Sesion) -> dict:
    try:
        estado = salon.traer(sesion, equipo, sede)
    except salon.ErrorDeSalon as error:
        raise _no_se_pudo(error) from error
    if estado is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Esa sede no tiene estado todavía."
        )
    return estado


class Estado(BaseModel):
    model_config = ConfigDict(extra="forbid")

    datos: dict[str, Any]
    rev_base: int | None = Field(default=None, ge=0)


@router.post("/estado/{sede}", status_code=status.HTTP_201_CREATED)
def crear(sede: str, cuerpo: Estado, equipo: EquipoActual, sesion: Sesion) -> dict:
    try:
        rev = salon.crear(sesion, equipo, sede, cuerpo.datos)
    except salon.ErrorDeSalon as error:
        raise _no_se_pudo(error) from error
    if rev is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"conflicto": True, "mensaje": "Otro equipo ya creó esta sede: relee."},
        )
    return {"rev": rev}


@router.put("/estado/{sede}")
def guardar(sede: str, cuerpo: Estado, equipo: EquipoActual, sesion: Sesion) -> dict:
    if cuerpo.rev_base is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Falta rev_base: la revisión sobre la que se hizo el cambio.",
        )
    try:
        rev = salon.guardar(sesion, equipo, sede, cuerpo.datos, cuerpo.rev_base)
    except salon.ErrorDeSalon as error:
        raise _no_se_pudo(error) from error
    if rev is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "conflicto": True,
                "mensaje": "Otro equipo guardó antes: relee y vuelve a intentar.",
            },
        )
    return {"rev": rev}


class Latido(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sede: str
    pantalla: str
    ticketera: bool = False


@router.post("/presencia", status_code=status.HTTP_204_NO_CONTENT)
def latir(cuerpo: Latido, equipo: EquipoActual, sesion: Sesion) -> Response:
    try:
        salon.latir(sesion, equipo, cuerpo.sede, cuerpo.pantalla, cuerpo.ticketera)
    except salon.ErrorDeSalon as error:
        raise _no_se_pudo(error) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/presencia/{sede}")
def presentes(sede: str, equipo: EquipoActual, sesion: Sesion) -> list[dict]:
    try:
        return salon.presentes(sesion, equipo, sede)
    except salon.ErrorDeSalon as error:
        raise _no_se_pudo(error) from error


__all__ = ["EquipoActual", "equipo_actual", "router"]
