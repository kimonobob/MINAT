"""Averiguar en qué dirección de la red local vive MINAT.

En un local, MINAT corre en una computadora y el mozo, la cocina y la caja
lo abren desde tablets y celulares por wifi. Para eso todos tienen que
escribir la misma dirección —`http://192.168.1.41:8000`— y esa IP la asigna
el router: cambia de local en local y a veces de un día para otro.

Esto la descubre sola, para no tener que buscarla a mano en la
configuración de Windows cada vez.
"""

from __future__ import annotations

import socket


def ip_de_la_red() -> str | None:
    """La IP de este equipo en la red local, o None si no está en ninguna.

    El truco: se abre un socket 'hacia' una dirección de internet pero **no
    se envía nada**. El sistema, solo con elegir por dónde saldría, revela
    qué IP local usaría — que es justo la que ven los demás equipos del
    local. Funciona aunque no haya internet: no se llega a conectar, solo se
    consulta la tabla de rutas.
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()
    return ip if not ip.startswith("127.") else None


def direcciones(puerto: int) -> dict:
    """Cómo se conecta cada quien, listo para mostrar.

    `este_equipo` es la de siempre —la máquina donde corre MINAT—; `la_red`
    es la que se teclea en las tablets y celulares del local.
    """
    ip = ip_de_la_red()
    return {
        "puerto": puerto,
        "ip_red": ip,
        "este_equipo": f"http://127.0.0.1:{puerto}",
        "la_red": f"http://{ip}:{puerto}" if ip else None,
        "hay_red": ip is not None,
    }


__all__ = ["direcciones", "ip_de_la_red"]
