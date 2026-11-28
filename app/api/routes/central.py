"""MINAT Central: recibe los partes de los locales y los muestra juntos.

Dos puertas distintas, con dos llaves distintas:

- `POST /central/reporte` lo llama **una instalación**, con su llave. Es lo
  único que una instalación puede hacer contra el central.
- `GET /central/instalaciones` y el alta los llama **el operador**, con la
  llave de administración o una cuenta de MINAT. Es su tablero.

Ojo con la puerta del operador: es la misma del panel maestro, y esa deja
pasar a las cuentas de NEGOCIO para que vean el suyo. Acá no hay "el suyo":
el tablero cruza todos los locales. Por eso cada ruta del operador exige
además ser de MINAT; sin eso, el dueño de un restaurante listaba los locales de
los demás y podía registrar una instalación y quedarse con su llave.

Lo que no hay, y no es un olvido: **ninguna ruta que emita**. El central
mira los locales; emitir por cuenta de un contribuyente desde acá sería
otra figura ante SUNAT, y la línea se defiende sola si no existe el botón.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Header, HTTPException, status

from app.api.dependencias import Sesion
from app.api.routes.maestro import Alcance, Operador, _exigir
from app.central.modelos import MINUTOS_PARA_DARLA_POR_CAIDA, Instalacion
from app.central.servicio import (
    ErrorDeInstalacion,
    anotar_parte,
    autenticar,
    listar_instalaciones,
    registrar_instalacion,
)
from app.core.config import settings
from app.core.usuarios import Permiso
from app.tributacion.domain.tiempo import ahora_peru_naive

router = APIRouter(prefix="/central", tags=["Central"])


def _solo_minat(alc: Alcance) -> None:
    """El central es de MINAT: ninguna cuenta de negocio entra, ni a mirar.

    403 y no 404: que el central existe no es un secreto, lo que no se
    entrega es lo que hay adentro.
    """
    if not alc.es_de_minat:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El tablero de instalaciones es solo para MINAT.",
        )


def instalacion_actual(
    sesion: Sesion, authorization: Annotated[str | None, Header()] = None
) -> Instalacion:
    """Resuelve qué local está reportando."""
    esquema, _, valor = (authorization or "").partition(" ")
    if esquema.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Falta la llave de instalación.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return autenticar(sesion, valor)
    except ErrorDeInstalacion as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(error),
            headers={"WWW-Authenticate": "Bearer"},
        ) from error


InstalacionActual = Annotated[Instalacion, Depends(instalacion_actual)]


@router.post("/reporte")
def recibir_reporte(
    instalacion: InstalacionActual,
    sesion: Sesion,
    parte: Annotated[dict, Body(description="El resumen que arma la instalación")],
) -> dict:
    """Recibe el parte de un local y lo guarda como su estado actual.

    Devuelve poco a propósito: la instalación no necesita nada del central
    para seguir trabajando, y si el central está caído tampoco debe
    estorbarle. Es un aviso, no una consulta.
    """
    anotar_parte(sesion, instalacion, parte)
    return {
        "recibido": True,
        "instalacion": instalacion.nombre,
        "en": instalacion.ultimo_reporte.isoformat(),
    }


@router.post("/instalaciones", status_code=status.HTTP_201_CREATED)
def dar_de_alta(
    alc: Operador,
    sesion: Sesion,
    nombre: Annotated[str, Body(embed=True, min_length=3, max_length=200)],
    ruc: Annotated[str, Body(embed=True, min_length=11, max_length=11)],
) -> dict:
    """Registra un local nuevo y entrega su llave.

    La llave se muestra **una sola vez**: en la base queda su huella. Va en
    el `.env` de esa instalación, en `MINAT_CENTRAL_LLAVE`.

    Pide CARTERA, como dar de alta un negocio: quien tiene esa llave puede
    escribir en el tablero a nombre de un local.
    """
    _solo_minat(alc)
    _exigir(alc, Permiso.CARTERA)
    creada = registrar_instalacion(sesion, nombre=nombre, ruc=ruc)
    return {
        "id": creada.instalacion.id,
        "nombre": creada.instalacion.nombre,
        "ruc": creada.instalacion.ruc,
        "llave": creada.llave,
        "aviso": "Se muestra una sola vez. Va en MINAT_CENTRAL_LLAVE del local.",
    }


@router.get("/instalaciones")
def ver_instalaciones(alc: Operador, sesion: Sesion) -> dict:
    """El tablero: todos los locales, los callados primero.

    Cada uno viene marcado como atrasado o al día. Eso importa más de lo
    que parece: veinte instalaciones con versiones distintas son veinte
    productos, y esa es la forma en que un solo sistema se convierte en
    veinte sin que nadie lo haya decidido. Verlo es el primer paso para
    que no pase.
    """
    _solo_minat(alc)
    ahora = ahora_peru_naive()
    filas = []
    for instalacion in listar_instalaciones(sesion):
        fila = instalacion.como_dict(ahora)
        suya = fila.get("version")
        fila["version_central"] = settings.APP_VERSION
        fila["al_dia"] = suya == settings.APP_VERSION if suya else None
        filas.append(fila)
    return {
        "cantidad": len(filas),
        "en_linea": sum(1 for f in filas if f["en_linea"]),
        "atrasadas": sum(1 for f in filas if f["al_dia"] is False),
        "version_central": settings.APP_VERSION,
        "minutos_para_darla_por_caida": MINUTOS_PARA_DARLA_POR_CAIDA,
        "instalaciones": filas,
    }
