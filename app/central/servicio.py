"""Alta de instalaciones, autenticación y recepción de partes."""

from __future__ import annotations

import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.central.modelos import Instalacion, generar_llave, huella
from app.tributacion.domain.tiempo import ahora_peru_naive


class ErrorDeInstalacion(Exception):
    """La instalación no existe, está desactivada o la llave no sirve."""


@dataclass(frozen=True)
class InstalacionCreada:
    """La llave viaja en claro una sola vez, igual que la de un negocio."""

    instalacion: Instalacion
    llave: str


def registrar_instalacion(sesion: Session, *, nombre: str, ruc: str) -> InstalacionCreada:
    """Da de alta un local nuevo y devuelve la llave que va en su `.env`."""
    llave = generar_llave()
    instalacion = Instalacion(nombre=nombre, ruc=ruc, llave_huella=huella(llave))
    sesion.add(instalacion)
    sesion.commit()
    sesion.refresh(instalacion)
    return InstalacionCreada(instalacion=instalacion, llave=llave)


def autenticar(sesion: Session, llave: str) -> Instalacion:
    """Resuelve qué instalación está reportando.

    Se busca por huella, como todo lo demás en MINAT: la llave en claro no
    se guarda ni se compara contra la base.
    """
    if not llave or not llave.strip():
        raise ErrorDeInstalacion("Falta la llave de instalación")
    instalacion = sesion.scalar(
        select(Instalacion).where(Instalacion.llave_huella == huella(llave.strip()))
    )
    if instalacion is None:
        raise ErrorDeInstalacion("Llave de instalación inválida")
    if not instalacion.activa:
        raise ErrorDeInstalacion(f"La instalación {instalacion.nombre} está desactivada")
    return instalacion


def anotar_parte(sesion: Session, instalacion: Instalacion, parte: dict) -> Instalacion:
    """Guarda el último parte, pisando el anterior.

    No se acumula historia a propósito. Esto es un tablero de estado —qué
    pasa ahora en cada local—, no un registro contable. Guardar 20
    instalaciones reportando cada 10 minutos, para siempre, sería juntar
    millones de filas que nadie va a leer.
    """
    instalacion.parte_json = json.dumps(parte, ensure_ascii=False)
    instalacion.ultimo_reporte = ahora_peru_naive()
    instalacion.reportes += 1
    sesion.commit()
    sesion.refresh(instalacion)
    return instalacion


def listar_instalaciones(sesion: Session) -> list[Instalacion]:
    """Todas, las calladas primero: son las que necesitan atención."""
    filas = list(sesion.scalars(select(Instalacion).order_by(Instalacion.nombre)))
    ahora = ahora_peru_naive()
    return sorted(filas, key=lambda i: (i.en_linea(ahora), i.nombre))


__all__ = [
    "ErrorDeInstalacion",
    "InstalacionCreada",
    "anotar_parte",
    "autenticar",
    "listar_instalaciones",
    "registrar_instalacion",
]
