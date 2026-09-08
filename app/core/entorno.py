"""Escribir configuración en el `.env` de ESTA instalación, sin pisar el resto.

MINAT se configura solo en varios momentos -al arrancar por primera vez, al
cargar un paquete de instalación, al pegar el token de consulta-. Todas esas
veces hay que tocar el mismo archivo sin borrar lo que ya tenía, así que la
maña de leer, mezclar y volver a escribir vive en un solo sitio.

El `.env` se busca en el directorio de trabajo: en el .exe es `MINAT-datos`;
en desarrollo, la raíz del repositorio.
"""

from __future__ import annotations

from pathlib import Path

from app.core.config import settings


def guardar(valores: dict[str, str], *, aplicar: bool = True) -> None:
    """Escribe (o actualiza) claves en el .env. Solo toca las que se le dan.

    Con `aplicar`, además las deja activas en esta corrida: sin eso habría
    que reiniciar para que el cambio surta efecto, y quien acaba de pegar su
    token espera que funcione ya.
    """
    if not valores:
        return

    ruta = Path(".env")
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
    pendientes = dict(valores)
    salida: list[str] = []
    for linea in lineas:
        cabeza = linea.split("=", 1)[0].strip()
        if cabeza in pendientes:
            salida.append(f"{cabeza}={pendientes.pop(cabeza)}")
        else:
            salida.append(linea)
    for clave, valor in pendientes.items():
        salida.append(f"{clave}={valor}")
    ruta.write_text("\n".join(salida) + "\n", encoding="utf-8")

    if aplicar:
        for clave, valor in valores.items():
            if hasattr(settings, clave):
                setattr(settings, clave, valor)


# Lo que un paquete de instalación puede traer configurado. Es una lista
# blanca a propósito: un paquete NO debería poder cambiar, por ejemplo, la
# llave maestra de la máquina que lo recibe ni a dónde apunta su base.
CLAVES_QUE_VIAJAN = (
    "MINAT_RUC_API_URL",
    "MINAT_RUC_API_TOKEN",
    "MINAT_DNI_API_URL",
    "MINAT_DNI_API_TOKEN",
    "MINAT_TIPO_CAMBIO_API_URL",
    "MINAT_TIPO_CAMBIO_API_TOKEN",
    "MINAT_ACTUALIZACION_URL",
    "MINAT_REPO_ACTUALIZACIONES",
)


def _alcanzable_desde_afuera(url: str) -> str | None:
    """Cambia `127.0.0.1`/`localhost` por la IP de esta máquina en la red.

    Es la trampa de mandar configuración a otro equipo: una dirección que
    apunta a "esta computadora" allá significa la SUYA, no la tuya, y el
    servicio nunca se encuentra. Si no hay IP de red, se prefiere no mandar
    nada antes que mandar algo que no va a funcionar.
    """
    from app.core.red import ip_de_la_red

    if "127.0.0.1" not in url and "localhost" not in url:
        return url
    ip = ip_de_la_red()
    if not ip:
        return None
    return url.replace("127.0.0.1", ip).replace("localhost", ip)


def config_que_viaja() -> dict[str, str]:
    """La configuración de ESTA máquina que tiene sentido mandar en un paquete.

    Las direcciones se reescriben para que sean alcanzables desde el otro
    equipo; lo que apunte a la propia máquina y no se pueda traducir, se cae.
    """
    salida: dict[str, str] = {}
    for clave in CLAVES_QUE_VIAJAN:
        valor = getattr(settings, clave, "")
        if not valor:
            continue
        if valor.startswith("http"):
            valor = _alcanzable_desde_afuera(valor)
            if not valor:
                continue
        salida[clave] = valor
    return salida


def filtrar_lo_que_viaja(valores: dict) -> dict[str, str]:
    """Deja pasar solo las claves permitidas de un paquete recibido."""
    return {
        k: str(v) for k, v in (valores or {}).items() if k in CLAVES_QUE_VIAJAN and v
    }


__all__ = ["CLAVES_QUE_VIAJAN", "config_que_viaja", "filtrar_lo_que_viaja", "guardar"]
