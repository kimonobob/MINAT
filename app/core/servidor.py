"""Dónde escucha MINAT, igual para `run.py` que para la app de escritorio.

Dos puertas como mucho, y ninguna en claro hacia la red:

- **este equipo**: HTTP en 127.0.0.1. Es la ventana de la app de escritorio
  y el navegador de la misma PC. No sale de la máquina, así que no hace falta
  cifrarlo.
- **la red del local** (solo con MINAT_RED_LOCAL): HTTPS en 0.0.0.0, con el
  certificado propio de esta instalación. Es la de las tablets.

Antes la app de escritorio escuchaba en 0.0.0.0 por HTTP: cualquiera en el
mismo wifi podía leer contraseñas, sesiones y la llave de la caja.

Las dos puertas comparten la aplicación pero no su arranque: el reintento,
el respaldo y el reportero viven una sola vez, con la primera.
"""

from __future__ import annotations

import asyncio
import contextlib
import socket
from dataclasses import dataclass
from pathlib import Path

from app.core import tls_local


@dataclass(frozen=True)
class Puerta:
    host: str
    puerto: int
    certificado: Path | None = None
    llave: Path | None = None

    @property
    def segura(self) -> bool:
        return self.certificado is not None

    @property
    def direccion(self) -> str:
        return f"{'https' if self.segura else 'http'}://{self.host}:{self.puerto}"


class PuertoOcupado(Exception):
    """Ya hay algo escuchando donde MINAT quería escuchar."""


def ocupado(puerto: int, host: str = "127.0.0.1") -> bool:
    """Si ya hay algo sirviendo ahí.

    Windows deja que dos procesos escuchen el mismo puerto, así que probar a
    atarse no basta: hay que intentar conectarse.
    """
    destino = "127.0.0.1" if host in ("0.0.0.0", "::") else host  # nosec B104 - se compara, no se escucha
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prueba:
        prueba.settimeout(1)
        return prueba.connect_ex((destino, puerto)) == 0


def puertas(
    *,
    host: str,
    puerto: int,
    red_local: bool,
    puerto_red: int,
    carpeta_tls: Path | None = None,
) -> list[Puerta]:
    """Las puertas de esta instalación. La primera es la principal."""
    principal = Puerta(host, puerto)
    if not red_local:
        return [principal]
    if ocupado(puerto_red):
        raise PuertoOcupado(
            f"El puerto {puerto_red} de la red del local ya está en uso. "
            "Ciérralo o cambia MINAT_PUERTO_RED."
        )
    certificado, llave = tls_local.asegurar(carpeta_tls)
    return [principal, Puerta("0.0.0.0", puerto_red, certificado, llave)]  # nosec B104 - puerta de la red, solo HTTPS


def servir(aplicacion, lista: list[Puerta], **opciones) -> None:
    """Atiende todas las puertas hasta que se pida cerrar.

    `opciones` va a uvicorn tal cual (log_level, proxy_headers...).
    """
    import uvicorn

    servidores = []
    for i, puerta in enumerate(lista):
        extra = {}
        if puerta.segura:
            extra = {
                "ssl_certfile": str(puerta.certificado),
                "ssl_keyfile": str(puerta.llave),
                "ssl_keyfile_password": (tls_local.frase() or b"").decode() or None,
            }
        configuracion = uvicorn.Config(
            aplicacion,
            host=puerta.host,
            port=puerta.puerto,
            # El arranque (reintento, respaldo, reportero) va una sola vez.
            lifespan="auto" if i == 0 else "off",
            **extra,
            **opciones,
        )
        servidores.append(uvicorn.Server(configuracion))

    asyncio.run(_todas(servidores))


async def _todas(servidores) -> None:
    # Solo la principal atiende Ctrl+C. Si las dos lo hicieran, la segunda le
    # quitaría el manejador a la primera y el proceso no terminaría.
    for secundario in servidores[1:]:
        secundario.capture_signals = contextlib.nullcontext
    tareas = [asyncio.create_task(s.serve()) for s in servidores]
    await asyncio.wait(tareas, return_when=asyncio.FIRST_COMPLETED)
    for servidor in servidores:
        servidor.should_exit = True
    await asyncio.gather(*tareas, return_exceptions=True)


__all__ = ["Puerta", "PuertoOcupado", "ocupado", "puertas", "servir"]
