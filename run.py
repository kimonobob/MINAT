import socket
import sys

import uvicorn

from app.core.config import settings

HOST = "127.0.0.1"
PORT = 8000


def puerto_ocupado(host: str, puerto: int) -> bool:
    """Detecta si ya hay algo sirviendo en el puerto.

    Windows permite que varios procesos escuchen el mismo puerto, así que un
    bind de prueba no basta: hay que intentar conectarse. Sin esta guarda, un
    servidor viejo puede seguir respondiendo con código antiguo y dar la
    impresión de que los cambios "no se aplican".
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prueba:
        prueba.settimeout(1)
        return prueba.connect_ex((host, puerto)) == 0


if __name__ == "__main__":
    if puerto_ocupado(HOST, PORT):
        print(
            f"ERROR: ya hay un proceso sirviendo en http://{HOST}:{PORT}\n"
            "Ciérralo antes de arrancar, o estarás probando código viejo.\n"
            "  Windows : netstat -ano | findstr :8000    y luego  taskkill /PID <pid> /F\n"
            "  Linux   : lsof -ti:8000 | xargs kill -9",
            file=sys.stderr,
        )
        raise SystemExit(1)

    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=settings.APP_ENV == "development",
    )
