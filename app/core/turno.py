"""Un solo proceso a la vez para cada tarea de fondo.

Con varios procesos sirviendo la misma instalación (uvicorn --workers 4, o
dos copias arrancadas por error), cada uno arrancaba su reintento, su
respaldo y su reportero: el mismo pendiente se reenviaba desde dos lados y
salían dos fotos por hora. Los candados que había eran de memoria y solo
valían dentro de un proceso.

Esto es un candado del sistema operativo sobre un archivo de la carpeta de
datos. Lo tiene un solo proceso del equipo; si ese proceso muere, el sistema
lo suelta solo y otro lo toma en su ronda siguiente. No coordina varios
servidores entre sí: eso pide una cola o un candado en la base, y mientras
no exista, MINAT corre en un solo servidor (docs/ARQUITECTURA_MINAT_1_0.md).
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

if os.name == "nt":
    import msvcrt

    def _bloquear(descriptor: int) -> None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)

    def _desbloquear(descriptor: int) -> None:
        os.lseek(descriptor, 0, os.SEEK_SET)
        msvcrt.locking(descriptor, msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _bloquear(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _desbloquear(descriptor: int) -> None:
        fcntl.flock(descriptor, fcntl.LOCK_UN)


class Turno:
    """El turno de una tarea: lo tiene a lo sumo un proceso del equipo."""

    def __init__(self, nombre: str, carpeta: Path | None = None) -> None:
        self.archivo = (carpeta or Path("data")) / f".turno-{nombre}"
        self._descriptor: int | None = None
        self._guarda = threading.Lock()

    @property
    def tomado(self) -> bool:
        return self._descriptor is not None

    def tomar(self) -> bool:
        """True si este proceso tiene el turno (ya lo tenía, o lo acaba de tomar)."""
        with self._guarda:
            if self._descriptor is not None:
                return True
            self.archivo.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(self.archivo, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                _bloquear(descriptor)
            except OSError:
                os.close(descriptor)
                return False
            self._descriptor = descriptor
            return True

    def soltar(self) -> None:
        with self._guarda:
            if self._descriptor is None:
                return
            try:
                _desbloquear(self._descriptor)
            finally:
                os.close(self._descriptor)
                self._descriptor = None


_turnos: dict[str, Turno] = {}


def es_mio(nombre: str) -> bool:
    """Si a este proceso le toca la tarea `nombre` en esta ronda.

    Se pregunta en cada ronda y no una vez al arrancar: si el proceso que la
    tenía murió, el siguiente la toma solo.
    """
    turno = _turnos.get(nombre)
    if turno is None:
        turno = _turnos.setdefault(nombre, Turno(nombre))
    return turno.tomar()


__all__ = ["Turno", "es_mio"]
