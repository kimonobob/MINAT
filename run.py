"""Arranca MINAT.

    python run.py

En desarrollo escucha solo en esta máquina y se recarga al guardar. En
producción escucha donde le digas y no se recarga: recargar en caliente un
servicio que está firmando comprobantes es pedir que un cambio a medio
guardar entre en producción sin que nadie lo decida.

Todo sale de la configuración, no de constantes acá:

    APP_HOST          127.0.0.1 en desarrollo; 0.0.0.0 detrás de un proxy
    APP_PORT          8000
    APP_PROXY         true si hay un proxy delante (Caddy, nginx)
    MINAT_RED_LOCAL   true para servir a las tablets del local, por HTTPS
                      (MINAT_PUERTO_RED, 8443), con el certificado propio

Sobre APP_PROXY, que es más importante de lo que parece: con un proxy
delante, la dirección que ve la aplicación es la del proxy, no la de quien
llamó. Sin esto, el registro de accesos anotaría siempre "127.0.0.1" y no
serviría para nada. Con esto encendido, uvicorn lee las cabeceras
X-Forwarded-For que pone el proxy.

Y por eso mismo **no lo enciendas sin un proxy delante**: si la aplicación
está expuesta directamente, cualquiera puede mandar esa cabecera y escribir
en tu registro la dirección que se le antoje.
"""

import sys

import uvicorn

from app.core import servidor
from app.core.config import settings


def opciones_de_uvicorn() -> dict:
    """Cómo trata uvicorn las cabeceras de un proxy, y su registro de accesos.

    Con proxy delante, la IP real y el esquema llegan en X-Forwarded-For y
    X-Forwarded-Proto. Se les cree solo si vienen de APP_PROXY_IPS: antes se
    les creía viniendo de cualquiera ("*"), y un cliente que llegara directo
    al servicio podía decir que venía por HTTPS o desde otra IP.
    """
    return {
        "proxy_headers": settings.APP_PROXY,
        "forwarded_allow_ips": settings.APP_PROXY_IPS if settings.APP_PROXY else None,
        "access_log": settings.es_desarrollo,
    }


def main() -> None:
    host, puerto = settings.APP_HOST, settings.APP_PORT

    # Sin esta guarda, un servidor viejo puede seguir respondiendo con código
    # antiguo y dar la impresión de que los cambios "no se aplican".
    if servidor.ocupado(puerto, host):
        print(
            f"ERROR: ya hay un proceso sirviendo en el puerto {puerto}\n"
            "Ciérralo antes de arrancar, o estarás probando código viejo.\n"
            "  Windows : netstat -ano | findstr :8000    y luego  taskkill /PID <pid> /F\n"
            "  Linux   : lsof -ti:8000 | xargs kill -9",
            file=sys.stderr,
        )
        raise SystemExit(1)

    if not settings.es_desarrollo and host in ("0.0.0.0", "::") and not settings.APP_PROXY:  # nosec B104 - se compara para negarse
        # Antes era un aviso y arrancaba igual. HTTP en toda la red deja las
        # contraseñas y las llaves de los negocios en claro por el wifi.
        print(
            "ERROR: HTTP en toda la red, sin proxy declarado.\n"
            "       Para las tablets del local: APP_HOST=127.0.0.1 y MINAT_RED_LOCAL=true\n"
            "       (HTTPS con el certificado propio). Para un servidor: un proxy\n"
            "       (Caddy o nginx) y APP_PROXY=true.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    # La base al esquema del código antes de atender a nadie: con copia
    # previa, y si algo falla queda como estaba y no se arranca.
    from app.core.migracion import ErrorDeMigracion, preparar_base

    try:
        resultado = preparar_base()
    except ErrorDeMigracion as error:
        print(f"ERROR: {error}", file=sys.stderr)
        raise SystemExit(1) from error
    if resultado.como not in ("nada", "nueva"):
        print(f"Base actualizada a {resultado.despues}. Copia previa: {resultado.copia}")

    # En producción, lo que no puede faltar (app/core/preparacion.py). Fuera
    # de producción no bloquea nada.
    from app.core.database import motor
    from app.core.preparacion import bloqueo_de_ambiente, bloqueos_de_arranque

    bloqueos = bloqueos_de_arranque()
    mezcla = bloqueo_de_ambiente(motor)
    if mezcla:
        bloqueos.append(mezcla)
    if bloqueos:
        print("ERROR: MINAT no está listo para atender:", file=sys.stderr)
        for bloqueo in bloqueos:
            print(f"  - {bloqueo.como_texto()}", file=sys.stderr)
        raise SystemExit(1)

    opciones = opciones_de_uvicorn()

    if settings.MINAT_RED_LOCAL:
        try:
            puertas = servidor.puertas(
                host=host,
                puerto=puerto,
                red_local=True,
                puerto_red=settings.MINAT_PUERTO_RED,
            )
        except servidor.PuertoOcupado as error:
            print(f"ERROR: {error}", file=sys.stderr)
            raise SystemExit(1) from error
        from app.main import app

        # Dos puertas no se recargan en caliente: con la red del local
        # encendida, el servicio corre como en producción.
        servidor.servir(app, puertas, **opciones)
        return

    uvicorn.run(
        "app.main:app",
        host=host,
        port=puerto,
        # Recargar en caliente solo en desarrollo. En un servicio que firma
        # comprobantes, un cambio a medio guardar no debe entrar solo.
        reload=settings.es_desarrollo,
        **opciones,
    )


if __name__ == "__main__":
    main()
