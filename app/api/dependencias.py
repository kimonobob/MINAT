"""Identidad del negocio que hace la petición.

Todo endpoint que emita algo depende de `negocio_actual`. Es lo que impide
que un negocio emita comprobantes a nombre de otro: el RUC no llega en el
cuerpo de la petición, se deduce de quién eres.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import obtener_sesion
from app.negocios.modelos import Negocio
from app.negocios.servicio import ErrorDeNegocio, autenticar

Sesion = Annotated[Session, Depends(obtener_sesion)]

_CABECERA_FALTANTE = (
    "Falta la llave de acceso. Envíala en la cabecera Authorization: Bearer minat_..."
)


def _llave_del_encabezado(authorization: str | None) -> str:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_CABECERA_FALTANTE,
            headers={"WWW-Authenticate": "Bearer"},
        )
    esquema, _, valor = authorization.partition(" ")
    if esquema.lower() != "bearer" or not valor.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_CABECERA_FALTANTE,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return valor.strip()


def negocio_actual(
    sesion: Sesion,
    authorization: Annotated[str | None, Header()] = None,
) -> Negocio:
    """Devuelve el negocio dueño de la llave, o corta la petición."""
    llave = _llave_del_encabezado(authorization)
    try:
        return autenticar(sesion, llave)
    except ErrorDeNegocio as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


NegocioActual = Annotated[Negocio, Depends(negocio_actual)]


__all__ = ["NegocioActual", "Sesion", "negocio_actual"]
