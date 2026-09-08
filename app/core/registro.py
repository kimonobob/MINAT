"""El registro de lo que pasa, para cuando MINAT corre sin nadie mirando.

Mientras esto se probaba a mano, `print` alcanzaba: la ventana estaba
abierta y el mensaje se leía. Corriendo como servicio en un servidor, un
`print` no va a ninguna parte — y justo los mensajes que se perdían son los
que uno quiere el día que algo falla: el respaldo que no se pudo escribir,
el certificado que no abre, el central que no contesta.

Dos decisiones:

- **Todo a stdout.** Sin archivos rotados ni configuración: quien supervise
  el proceso (systemd, NSSM, Docker) ya sabe recoger stdout, y hacerlo dos
  veces solo consigue tener los mensajes partidos en dos sitios.
- **Nunca se registra un secreto.** Ni llaves, ni contraseñas, ni el
  contenido de un comprobante. Un registro es un archivo más que se copia,
  se manda por correo y termina en sitios donde nadie pensó.
"""

from __future__ import annotations

import logging
import sys

FORMATO = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
FECHA = "%Y-%m-%d %H:%M:%S"


def configurar(nivel: str = "INFO") -> None:
    """Deja el registro listo. Se llama una vez, al crear la aplicación."""
    raiz = logging.getLogger("minat")
    if raiz.handlers:  # ya configurado: no duplicar líneas
        return
    manejador = logging.StreamHandler(sys.stdout)
    manejador.setFormatter(logging.Formatter(FORMATO, datefmt=FECHA))
    raiz.addHandler(manejador)
    raiz.setLevel(nivel)
    # Que no suba también al registro raíz, o cada línea sale dos veces
    # cuando uvicorn configura el suyo.
    raiz.propagate = False


def obtener(nombre: str) -> logging.Logger:
    """Un registro por módulo: `minat.tributacion`, `minat.central`…"""
    return logging.getLogger(f"minat.{nombre}")


__all__ = ["configurar", "obtener"]
