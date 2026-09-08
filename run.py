"""Arranca MINAT.

    python run.py

En desarrollo escucha solo en esta máquina y se recarga al guardar. En
producción escucha donde le digas y no se recarga: recargar en caliente un
servicio que está firmando comprobantes es pedir que un cambio a medio
guardar entre en producción sin que nadie lo decida.

Todo sale de la configuración, no de constantes acá:

    APP_HOST     127.0.0.1 en desarrollo; 0.0.0.0 detrás de un proxy
    APP_PORT     8000
    APP_PROXY    true si hay un proxy delante (Caddy, nginx)

Sobre APP_PROXY, que es más importante de lo que parece: con un proxy
delante, la dirección que ve la aplicación es la del proxy, no la de quien
llamó. Sin esto, el registro de accesos anotaría siempre "127.0.0.1" y no
serviría para nada. Con esto encendido, uvicorn lee las cabeceras
X-Forwarded-For que pone el proxy.

Y por eso mismo **no lo enciendas sin un proxy delante**: si la aplicación
está expuesta directamente, cualquiera puede mandar esa cabecera y escribir
en tu registro la dirección que se le antoje.
"""

import socket
import sys

import uvicorn

from app.core.config import settings


def puerto_ocupado(host: str, puerto: int) -> bool:
    """Detecta si ya hay algo sirviendo en el puerto.

    Windows permite que varios procesos escuchen el mismo puerto, así que un
    bind de prueba no basta: hay que intentar conectarse. Sin esta guarda, un
    servidor viejo puede seguir respondiendo con código antiguo y dar la
    impresión de que los cambios "no se aplican".
    """
    destino = "127.0.0.1" if host in ("0.0.0.0", "::") else host
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as prueba:
        prueba.settimeout(1)
        return prueba.connect_ex((destino, puerto)) == 0


def main() -> None:
    host, puerto = settings.APP_HOST, settings.APP_PORT

    if puerto_ocupado(host, puerto):
        print(
            f"ERROR: ya hay un proceso sirviendo en el puerto {puerto}\n"
            "Ciérralo antes de arrancar, o estarás probando código viejo.\n"
            "  Windows : netstat -ano | findstr :8000    y luego  taskkill /PID <pid> /F\n"
            "  Linux   : lsof -ti:8000 | xargs kill -9",
            file=sys.stderr,
        )
        raise SystemExit(1)

    if not settings.es_desarrollo and host in ("0.0.0.0", "::") and not settings.APP_PROXY:
        print(
            "AVISO: escuchando en toda la red sin proxy declarado.\n"
            "       Sin HTTPS delante, las llaves de los negocios viajan en claro.\n"
            "       Pon un proxy (Caddy o nginx) y APP_PROXY=true.",
            file=sys.stderr,
        )

    uvicorn.run(
        "app.main:app",
        host=host,
        port=puerto,
        # Recargar en caliente solo en desarrollo. En un servicio que firma
        # comprobantes, un cambio a medio guardar no debe entrar solo.
        reload=settings.es_desarrollo,
        # Con proxy delante, la IP real llega en X-Forwarded-For. Sin esto el
        # registro de accesos anotaría siempre la del proxy.
        proxy_headers=settings.APP_PROXY,
        forwarded_allow_ips="*" if settings.APP_PROXY else None,
        access_log=settings.es_desarrollo,
    )


if __name__ == "__main__":
    main()
