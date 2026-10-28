"""Actualizaciones firmadas, bajadas de GitHub Releases.

La idea, y por qué así: MINAT se instala en la PC de cada local, pero el
código lo desarrollas tú. Cuando arreglas un bug o mejoras la caja, quieres
que le llegue a todos sin ir local por local. Esto lo hace: cada MINAT, con
internet, mira el último release del repositorio y, si hay algo más nuevo,
lo baja y lo aplica.

La pieza que hace que esto no sea un agujero de seguridad es la **firma**.
Un manifiesto sin firmar sería una invitación a que cualquiera que tome el
repositorio -o se meta en medio- te haga ejecutar su código en las PCs de
tus clientes. Por eso el manifiesto va firmado con la clave privada de
MINAT (la misma familia que las licencias), y cada instalación lo verifica
con la clave pública que trae adentro. Un paquete que no venga firmado por
ti, no se aplica. Punto.

Dos cosas se pueden actualizar:

- **La interfaz** (el sistema del local: HTML/JS/CSS). Son archivos: se
  bajan, se verifica su hash, y se reemplaza la carpeta. Sin reiniciar nada.
- **El motor** (el propio MINAT.exe). No se puede sobreescribir un programa
  mientras corre, así que se deja el nuevo al lado y un ayudante lo cambia
  cuando MINAT se cierra, y lo vuelve a abrir.
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import json
import shutil
import socket
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from app.core import licencia
from app.core.config import settings
from app.core.registro import obtener

registro = obtener(__name__)

# Nombre del manifiesto dentro del release. Es el índice firmado: dice qué
# versión hay y qué archivos la componen.
MANIFIESTO = "manifiesto.json"


class ErrorDeActualizacion(Exception):
    """No se pudo revisar, bajar, o el paquete no viene firmado por MINAT."""


class DestinoNoPermitido(ErrorDeActualizacion):
    """Una dirección a la que el actualizador no va."""


# --- a dónde puede ir el actualizador ----------------------------------------
#
# La firma garantiza que de cualquier dirección solo puede venir un paquete
# legítimo de MINAT, o ninguno. Lo que no garantiza es a qué direcciones va
# el servidor a preguntar: quien administra un negocio puede escribir la
# fuente, y sin esto MINAT habría ido a donde le dijeran, incluidas las
# direcciones internas del servidor (169.254.169.254, su propio 127.0.0.1)
# y adonde lo mandara una redirección (reauditoría, REAUD-04).

# La red compartida de los proveedores (100.64.0.0/10): ahí vive Tailscale,
# que es como se prueba desde la PC de desarrollo.
_COMPARTIDA = ipaddress.ip_network("100.64.0.0/10")


def red_privada_permitida() -> bool:
    """Si se puede actualizar desde la red del local (o Tailscale).

    En beta sí: es como se prueba, sirviendo el paquete desde la PC de
    desarrollo (scripts/servir_actualizacion.py). En producción no: ahí las
    actualizaciones vienen de GitHub. MINAT_ACTUALIZACION_RED_PRIVADA lo
    fuerza, y solo se cambia en el .env, no desde la consola.
    """
    valor = settings.MINAT_ACTUALIZACION_RED_PRIVADA
    return (not settings.en_produccion) if valor is None else valor


def motivo_para_no_ir(url: str) -> str | None:
    """Por qué el actualizador no va a esa dirección; None si puede ir.

    Se mira cada dirección a la que resuelve el nombre, no solo el nombre.
    """
    partes = urlsplit(url)
    if partes.scheme not in ("http", "https"):
        return "solo direcciones http o https"
    if partes.username or partes.password:
        return "la dirección no puede llevar usuario ni contraseña"
    host = partes.hostname
    if not host:
        return "a la dirección le falta el servidor"
    try:
        puerto = partes.port or (443 if partes.scheme == "https" else 80)
        resueltas = {
            info[4][0] for info in socket.getaddrinfo(host, puerto, type=socket.SOCK_STREAM)
        }
    except ValueError:
        return "el puerto no es válido"
    except OSError:
        return f"no se encuentra {host}"

    privada = red_privada_permitida()
    for cruda in resueltas:
        ip = ipaddress.ip_address(cruda.split("%")[0])
        if ip.is_loopback:
            return f"{host} es este mismo equipo"
        if ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
            return f"{host} apunta a {ip}, una dirección interna que no se visita"
        interna = ip.is_private or (ip.version == 4 and ip in _COMPARTIDA)
        if interna and not privada:
            return f"{host} es de una red privada; en producción se actualiza desde GitHub"
        if not interna and partes.scheme != "https":
            return "hacia internet, solo por https"
    return None


def _vigilar(peticion: httpx.Request) -> None:
    """Corre antes de CADA pedido del actualizador, redirecciones incluidas."""
    motivo = motivo_para_no_ir(str(peticion.url))
    if motivo:
        raise DestinoNoPermitido(f"El actualizador no va a {peticion.url.host}: {motivo}.")


def cliente(timeout: float, transporte: httpx.BaseTransport | None = None) -> httpx.Client:
    """El único cliente HTTP del actualizador: con la vigilancia puesta."""
    return httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        max_redirects=5,
        event_hooks={"request": [_vigilar]},
        transport=transporte,
    )


@dataclass(frozen=True)
class Actualizacion:
    """Lo que hay disponible, ya verificado contra la firma de MINAT."""

    version: str
    notas: str
    hay_interfaz: bool
    hay_motor: bool
    # URLs de descarga de los assets, resueltas del release.
    url_interfaz: str | None
    sha_interfaz: str | None
    url_motor: str | None
    sha_motor: str | None


def _a_tupla(version: str) -> tuple[int, ...]:
    """'0.3.0' -> (0, 3, 0). Lo no numérico se ignora, para no reventar."""
    partes = []
    for trozo in str(version).split("."):
        numero = "".join(ch for ch in trozo if ch.isdigit())
        partes.append(int(numero) if numero else 0)
    return tuple(partes)


def hay_mas_nueva(actual: str, candidata: str) -> bool:
    """¿`candidata` es una versión posterior a `actual`?"""
    return _a_tupla(candidata) > _a_tupla(actual)


def _verificar_manifiesto(crudo: bytes) -> dict:
    """Abre el manifiesto y comprueba que lo firmó MINAT. Si no, falla.

    Formato: `{"payload": "<b64 de los bytes JSON firmados>", "firma": "..."}`.
    Se verifica la firma sobre esos bytes exactos -sin re-serializar, para no
    depender de espacios ni orden- y recién entonces se leen.
    """
    try:
        sobre = json.loads(crudo.decode("utf-8"))
        payload_b64 = sobre["payload"]
        firma = sobre["firma"]
        payload = licencia._b64d(payload_b64)
    except (ValueError, KeyError, TypeError) as error:
        raise ErrorDeActualizacion(
            "El manifiesto está dañado o no tiene el formato esperado."
        ) from error

    if not licencia.verificar_firma(payload, firma):
        raise ErrorDeActualizacion(
            "El manifiesto no está firmado por MINAT. Por seguridad no se aplica."
        )
    try:
        return json.loads(payload.decode("utf-8"))
    except ValueError as error:
        raise ErrorDeActualizacion("El manifiesto firmado no es JSON válido.") from error


def _ultimo_release(repo: str, cliente: httpx.Client) -> dict:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    r = cliente.get(url, headers={"Accept": "application/vnd.github+json"})
    if r.status_code == 404:
        raise ErrorDeActualizacion("El repositorio no tiene releases publicados todavía.")
    r.raise_for_status()
    return r.json()


def _asset(release: dict, nombre: str) -> dict | None:
    for a in release.get("assets", []):
        if a.get("name") == nombre:
            return a
    return None


def _construir(datos: dict, resolver) -> Actualizacion | None:
    """Arma la Actualizacion a partir del manifiesto verificado.

    `resolver(archivo)` devuelve la URL de descarga de ese asset, o None si
    no está. Es lo único que cambia entre las dos fuentes -URL directa o
    GitHub-; el resto es igual.
    """
    version = str(datos.get("version", "")).strip()
    if not version or not hay_mas_nueva(settings.APP_VERSION, version):
        return None
    interfaz = datos.get("interfaz") or {}
    motor = datos.get("motor") or {}
    url_int = resolver(interfaz.get("archivo", "")) if interfaz else None
    url_mot = resolver(motor.get("archivo", "")) if motor else None
    return Actualizacion(
        version=version,
        notas=str(datos.get("notas", "")),
        hay_interfaz=url_int is not None,
        hay_motor=url_mot is not None,
        url_interfaz=url_int,
        sha_interfaz=interfaz.get("sha256") if url_int else None,
        url_motor=url_mot,
        sha_motor=motor.get("sha256") if url_mot else None,
    )


def revisar() -> Actualizacion | None:
    """Mira la última versión publicada y, si hay algo más nuevo, la describe.

    Dos fuentes: una URL directa (`MINAT_ACTUALIZACION_URL`, para probar sin
    GitHub) o un repositorio de GitHub (`MINAT_REPO_ACTUALIZACIONES`). La URL
    directa gana si está puesta.

    Devuelve None cuando ya se está al día. Lanza ErrorDeActualizacion solo
    ante un problema de verdad; el que llama decide si eso se muestra o se
    traga -revisar no debería tumbar nada-.
    """
    url_directa = settings.MINAT_ACTUALIZACION_URL.strip()
    repo = settings.MINAT_REPO_ACTUALIZACIONES.strip()
    if not url_directa and not repo:
        raise ErrorDeActualizacion("No hay fuente de actualizaciones configurada.")

    try:
        with cliente(15) as http:
            if url_directa:
                base = url_directa.rstrip("/")
                crudo = http.get(f"{base}/{MANIFIESTO}").content
                datos = _verificar_manifiesto(crudo)
                return _construir(datos, lambda archivo: f"{base}/{archivo}" if archivo else None)

            release = _ultimo_release(repo, http)
            manifiesto_asset = _asset(release, MANIFIESTO)
            if manifiesto_asset is None:
                raise ErrorDeActualizacion(f"El release no incluye {MANIFIESTO}.")
            crudo = http.get(manifiesto_asset["browser_download_url"]).content
            datos = _verificar_manifiesto(crudo)

            def _por_nombre(archivo: str):
                a = _asset(release, archivo) if archivo else None
                return a["browser_download_url"] if a else None

            return _construir(datos, _por_nombre)
    except httpx.HTTPError as error:
        raise ErrorDeActualizacion(f"No se pudo consultar las actualizaciones: {error}") from error


def _bajar_verificado(url: str, sha256: str | None) -> bytes:
    with cliente(120) as http:
        datos = http.get(url).content
    if sha256:
        real = hashlib.sha256(datos).hexdigest()
        if real.lower() != sha256.lower():
            raise ErrorDeActualizacion(
                "El archivo bajado no coincide con su huella firmada. Se descarta."
            )
    return datos


def aplicar_interfaz(act: Actualizacion, destino: Path) -> None:
    """Baja la interfaz nueva y reemplaza la carpeta del local, con respaldo.

    Es lo de bajo riesgo: son archivos. Se extrae a un lado, y solo si todo
    salió bien se cambia la carpeta vieja por la nueva, guardando la anterior
    por si hay que volver.
    """
    if not act.url_interfaz:
        raise ErrorDeActualizacion("Esta actualización no trae interfaz.")
    datos = _bajar_verificado(act.url_interfaz, act.sha_interfaz)

    destino = Path(destino)
    temporal = destino.parent / (destino.name + ".nueva")
    if temporal.exists():
        shutil.rmtree(temporal, ignore_errors=True)
    temporal.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(io.BytesIO(datos)) as z:
            z.extractall(temporal)
    except zipfile.BadZipFile as error:
        shutil.rmtree(temporal, ignore_errors=True)
        raise ErrorDeActualizacion("El paquete de interfaz no es un zip válido.") from error

    respaldo = destino.parent / (destino.name + ".anterior")
    if destino.exists():
        shutil.rmtree(respaldo, ignore_errors=True)
        destino.rename(respaldo)
    try:
        temporal.rename(destino)
    except OSError:
        # Si el cambio falla, se restaura lo anterior antes de rendirse.
        if respaldo.exists() and not destino.exists():
            respaldo.rename(destino)
        raise
    shutil.rmtree(respaldo, ignore_errors=True)
    registro.info("Interfaz actualizada a la versión %s", act.version)


def preparar_motor(act: Actualizacion, exe_actual: Path) -> Path:
    """Baja el MINAT.exe nuevo y lo deja listo para que un ayudante lo cambie.

    No se puede sobreescribir el .exe en marcha, así que se guarda al lado y
    se escribe un `.bat` que espera a que MINAT cierre, reemplaza el archivo
    y lo vuelve a abrir. Devuelve la ruta del .bat; dispararlo y salir es
    decisión de quien llama.
    """
    if not act.url_motor:
        raise ErrorDeActualizacion("Esta actualización no trae motor.")
    datos = _bajar_verificado(act.url_motor, act.sha_motor)

    exe_actual = Path(exe_actual)
    nuevo = exe_actual.parent / "MINAT-nuevo.exe"
    nuevo.write_bytes(datos)

    bat = exe_actual.parent / "aplicar-actualizacion.bat"
    # `cd /d "%~dp0"` es lo que hace que esto funcione: el .bat puede
    # arrancar con cualquier directorio de trabajo, y sin esto el `move`
    # buscaría el .exe donde no está. Se espera a que MINAT cierre porque
    # Windows no deja reemplazar un programa en marcha.
    bat.write_text(
        "@echo off\r\n"
        'cd /d "%~dp0"\r\n'
        "echo Instalando la actualizacion de MINAT...\r\n"
        ":esperar\r\n"
        'tasklist /FI "IMAGENAME eq MINAT.exe" 2>nul | find /I "MINAT.exe" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto esperar\r\n"
        ")\r\n"
        # La versión que estaba queda al lado: volver atrás es renombrarla
        # (docs/PILOTO.md, "Cómo volver atrás").
        f'copy /Y "{exe_actual.name}" "{exe_actual.stem}-anterior{exe_actual.suffix}" >nul\r\n'
        f'move /Y "{nuevo.name}" "{exe_actual.name}" >nul\r\n'
        "if errorlevel 1 (\r\n"
        "  echo No se pudo reemplazar el programa. Cierra MINAT y vuelve a intentar.\r\n"
        "  pause\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        f'start "" "{exe_actual.name}"\r\n'
        '(goto) 2>nul & del "%~f0"\r\n',
        encoding="utf-8",
    )
    registro.info("Motor %s bajado y en espera de reinicio", act.version)
    return bat


__all__ = [
    "Actualizacion",
    "ErrorDeActualizacion",
    "aplicar_interfaz",
    "hay_mas_nueva",
    "preparar_motor",
    "revisar",
]
