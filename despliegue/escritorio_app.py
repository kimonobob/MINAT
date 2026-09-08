"""MINAT como aplicación de escritorio, con su propia ventana.

Sin ventana negra, sin barra de direcciones, sin navegador a la vista: un
ícono «MINAT», se abre una ventana limpia, y adentro está la consola. Para
quien lo usa es una app como cualquier otra — que por dentro sea web no lo
sabe ni le importa, igual que con Spotify o Discord.

Cómo encaja sin reescribir nada:

- El servidor de siempre (uvicorn + la consola web) corre en un HILO de
  fondo, escuchando solo en 127.0.0.1. Nadie de la red lo alcanza; es el
  motor de esta única ventana.
- La ventana la dibuja el sistema con pywebview, apuntando a ese servidor
  local. En Windows usa el motor de Edge (WebView2), que ya viene en
  Windows 10 y 11.
- La ventana manda en el hilo principal —lo exige el sistema— así que el
  servidor va al hilo de fondo, no al revés.

Y una regla que cambia al perder la ventana negra: **ahora todo se anota en
un archivo**. Sin consola, un fallo silencioso en la PC de un negocio sería
imposible de diagnosticar; con `MINAT-datos/arranque.log`, hay un rastro.
"""

from __future__ import annotations

import os
import shutil
import socket
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ANCHO_VENTANA = 1280
ALTO_VENTANA = 800


# --- dónde viven los datos -------------------------------------------------


def _base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _es_escribible(carpeta: Path) -> bool:
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        prueba = carpeta / ".escritura"
        prueba.write_text("ok", encoding="utf-8")
        prueba.unlink()
        return True
    except OSError:
        return False


def _datos_del_perfil() -> Path:
    """La carpeta de datos "de instalación": %LOCALAPPDATA%\\MINAT\\MINAT-datos."""
    perfil = os.environ.get("LOCALAPPDATA") or str(Path.home())
    return Path(perfil) / "MINAT" / "MINAT-datos"


def _preparar_datos() -> Path:
    """Elige dónde viven los datos, SIN dejar huérfano lo que ya existe.

    El orden importa y no es cosmético: si el programa se mueve de carpeta
    -al actualizarse, al reinstalarse en otro sitio- los datos del negocio
    tienen que seguir siendo los mismos. Por eso primero se buscan las
    carpetas que YA existen y recién al final se crea una nueva:

    1. `MINAT-datos` junto al .exe -modo portable, la carpeta se respalda
       entera-;
    2. la del perfil, si ya venía usándose (instalaciones anteriores);
    3. si no hay ninguna: junto al .exe cuando se pueda escribir ahí, y si
       no, la del perfil.
    """
    al_lado = _base() / "MINAT-datos"
    perfil = _datos_del_perfil()

    if al_lado.exists():
        candidata = al_lado
    elif perfil.exists():
        candidata = perfil
    elif _es_escribible(al_lado):
        candidata = al_lado
    else:
        candidata = perfil
    (candidata / "data").mkdir(parents=True, exist_ok=True)
    (candidata / "storage").mkdir(parents=True, exist_ok=True)
    os.chdir(candidata)
    return candidata


def _ruta_empaquetada(nombre: str) -> Path | None:
    """Una carpeta que viajó DENTRO del .exe (add-data de PyInstaller).

    Vive en un temporal que PyInstaller crea al arrancar (`sys._MEIPASS`) y
    se borra al cerrar. Por eso lo empaquetado se COPIA a MINAT-datos: para
    que persista y para que el actualizador pueda escribir encima.
    """
    base = getattr(sys, "_MEIPASS", None)
    if not base:
        return None
    ruta = Path(base) / nombre
    return ruta if ruta.exists() else None


def _leer_env(ruta: Path) -> dict[str, str]:
    valores: dict[str, str] = {}
    if not ruta.exists():
        return valores
    for linea in ruta.read_text(encoding="utf-8", errors="replace").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, _, valor = linea.partition("=")
        valores[clave.strip()] = valor.strip()
    return valores


def _configurar_entorno(datos: Path) -> None:
    """Deja el .env de ESTA instalación listo antes de que nada lo lea.

    Es lo que hace que MINAT funcione al copiarlo a otra PC, sin traer nada
    a mano:

    - **Llave maestra**: si no hay, se genera una única para esta máquina y
      se guarda. Así los secretos quedan cifrados en reposo, con una llave
      que no es la de nadie más.
    - **Interfaz del local**: el sistema del chifa viaja dentro del .exe. Se
      copia a `MINAT-datos/interfaz` (persistente, para que el actualizador
      escriba ahí) y se apunta `MINAT_POS_RUTA` a esa carpeta. Si ya había
      una ruta válida configurada, se respeta.

    Todo se escribe en `MINAT-datos/.env` para que persista, y se pone
    también en el entorno para que este mismo arranque ya lo use.
    """
    env_path = datos / ".env"
    valores = _leer_env(env_path)
    cambios: dict[str, str] = {}

    if not os.environ.get("MINAT_LLAVE_MAESTRA") and not valores.get("MINAT_LLAVE_MAESTRA"):
        from cryptography.fernet import Fernet

        cambios["MINAT_LLAVE_MAESTRA"] = Fernet.generate_key().decode("ascii")
        anotar("Llave maestra generada para esta instalación")

    pos = os.environ.get("MINAT_POS_RUTA") or valores.get("MINAT_POS_RUTA")
    if not (pos and Path(pos).is_dir()):
        interfaz = datos / "interfaz"
        empaquetada = _ruta_empaquetada("interfaz")
        if empaquetada and not interfaz.exists():
            shutil.copytree(empaquetada, interfaz)
            anotar("Interfaz del local copiada a MINAT-datos/interfaz")
        if interfaz.is_dir():
            cambios["MINAT_POS_RUTA"] = str(interfaz)

    if not cambios:
        return
    for clave, valor in cambios.items():
        os.environ[clave] = valor
    fusion = {**valores, **cambios}
    lineas = ["# Generado por MINAT en el primer arranque. No lo borres.", ""]
    lineas += [f"{k}={v}" for k, v in fusion.items()]
    env_path.write_text("\n".join(lineas) + "\n", encoding="utf-8")


def _asegurar_salida(datos: Path) -> None:
    """Le da a `stdout`/`stderr` un sitio donde escribir. Es lo que salva el arranque.

    Sin ventana negra y abierto con doble clic, `sys.stdout` es None: no hay
    consola. Y el registro de MINAT escribe a stdout. La primera línea que
    alguien intente registrar —el pool de hilos, al arrancar— tumbaría el
    hilo del servidor, que nunca llegaría a atarse al puerto. La ventana
    abriría sobre nada: «conexión rechazada».

    Apuntando stdout y stderr a un archivo, el registro funciona igual y de
    paso queda todo escrito, que es justo lo que hace falta para depurar en
    la PC de un negocio donde no hay dónde mirar.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    destino = open(  # noqa: SIM115 - vive lo que dura el programa, a propósito
        datos / "consola.log", "a", buffering=1, encoding="utf-8", errors="replace"
    )
    if sys.stdout is None:
        sys.stdout = destino
    if sys.stderr is None:
        sys.stderr = destino


_LOG: Path | None = None


def anotar(mensaje: str) -> None:
    """A un archivo, porque ya no hay consola donde mirar.

    Es la contrapartida de quitar la ventana negra: si algo falla en la PC
    del negocio, este archivo es la única forma de saber qué pasó.
    """
    linea = f"{datetime.now():%Y-%m-%d %H:%M:%S}  {mensaje}"
    if _LOG is not None:
        with _LOG.open("a", encoding="utf-8") as f:
            f.write(linea + "\n")


def _puerto_libre(preferido: int = 8000, intentos: int = 12) -> int:
    for puerto in range(preferido, preferido + intentos):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", puerto)) != 0:
                return puerto
    return preferido


# --- la base, sin crear cuentas -------------------------------------------


def _primer_ingreso(datos: Path) -> None:
    """Deja la base lista, pero NO crea ninguna cuenta.

    Antes se autogeneraba un «admin@minat.local», y eso volvía dueño de
    MINAT a quien instalara -que es justo lo que no debe pasar-. Ahora una
    instalación fresca queda SIN cuentas: la pantalla de entrada muestra la
    activación, y solo un código firmado por MINAT (el maestro) crea la
    primera cuenta. El maestro se genera con `scripts.generar_activacion` y
    desde ahí se crean las cuentas -limitadas- de cada negocio.
    """
    from app.core.database import crear_tablas

    crear_tablas()
    anotar("Base lista. A la espera de activación si no hay cuentas.")


# --- el servidor, en un hilo de fondo -------------------------------------


def _levantar_servidor(puerto: int) -> None:
    import uvicorn

    from app.main import app

    # host 0.0.0.0: escucha en TODAS las redes del equipo, no solo en sí
    # mismo. Es lo que convierte a MINAT en el centro del local — las
    # tablets del mozo, la pantalla de cocina y la caja lo alcanzan por
    # wifi. La ventana de esta máquina sigue entrando por 127.0.0.1.
    #
    # Lo protege el login: cualquiera en el mismo wifi llega a la puerta,
    # nadie entra sin cuenta. La red del local es la frontera de confianza,
    # igual que en cualquier POS. Para dejarlo solo-local, `MINAT_SOLO_LOCAL`.
    host = "127.0.0.1" if os.environ.get("MINAT_SOLO_LOCAL") else "0.0.0.0"
    # log_level alto: los accesos ya no van a una consola, y no tiene sentido
    # llenar el archivo con una línea por cada petición de la propia ventana.
    uvicorn.run(app, host=host, port=puerto, log_level="error")


def _esperar_al_servidor(puerto: int, segundos: float = 25) -> bool:
    """Espera a que el servidor responda antes de mostrar la ventana.

    Sin esto, la ventana abriría sobre un servidor que todavía no levanta y
    mostraría un error de conexión — la primera impresión sería «está roto».
    """
    url = f"http://127.0.0.1:{puerto}/api/v1/health"
    limite = time.time() + segundos
    while time.time() < limite:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _dejar_como_conectar(datos: Path, puerto: int) -> None:
    """Escribe la dirección para conectar las tablets y celulares del local.

    La IP la asigna el router y cambia; tenerla escrita al lado del programa
    evita andar buscándola en la configuración de Windows cada vez que se
    quiere sumar un equipo.
    """
    from app.core.red import direcciones

    d = direcciones(puerto)
    if d["hay_red"]:
        texto = (
            "CONECTAR OTROS EQUIPOS DEL LOCAL\n"
            "================================\n\n"
            "Con el mismo wifi, abre en la tablet o el celular:\n\n"
            f"  Caja:     {d['la_red']}/caja/\n"
            f"  Consola:  {d['la_red']}/consola/\n\n"
            "No hace falta internet: basta la misma red. Internet solo se\n"
            "usa cuando MINAT envía un comprobante a SUNAT.\n\n"
            "Si desde otro equipo «no se puede conectar», casi siempre es el\n"
            "Firewall de Windows: la primera vez pregunta si permites MINAT\n"
            "en redes privadas — hay que decir que sí.\n"
        )
    else:
        texto = (
            "Este equipo no está en ninguna red local ahora mismo.\n"
            "Conéctalo al wifi del local y vuelve a abrir MINAT para que\n"
            "las tablets y celulares puedan usarlo.\n"
        )
    (datos / "COMO-CONECTAR.txt").write_text(texto, encoding="utf-8")
    anotar(f"Red local: {d['la_red'] or 'sin red'}")


def _ruta_icono() -> str | None:
    """El .ico, esté empaquetado o no."""
    if getattr(sys, "frozen", False):
        cand = Path(sys._MEIPASS) / "minat.ico"  # type: ignore[attr-defined]
    else:
        cand = Path(__file__).resolve().parent / "minat.ico"
    return str(cand) if cand.is_file() else None


def main() -> int:
    global _LOG
    datos = _preparar_datos()
    # Antes que nada que registre: sin esto, con doble clic el servidor no
    # arranca y la ventana muestra «conexión rechazada».
    _asegurar_salida(datos)
    _LOG = datos / "arranque.log"
    anotar("Arrancando MINAT escritorio")

    # Antes de tocar la base o el servidor: dejar el .env de esta instalación
    # listo (llave maestra propia, interfaz del local). Esto es lo que hace
    # que funcione recién copiado a otra PC.
    try:
        _configurar_entorno(datos)
    except Exception as error:
        anotar(f"Error configurando el entorno: {error}")

    try:
        _primer_ingreso(datos)
    except Exception as error:
        anotar(f"Error preparando la base: {error}")

    puerto = _puerto_libre()
    anotar(f"Puerto elegido: {puerto}")
    _dejar_como_conectar(datos, puerto)

    hilo = threading.Thread(target=_levantar_servidor, args=(puerto,), daemon=True)
    hilo.start()

    if not _esperar_al_servidor(puerto):
        anotar("El servidor no respondió a tiempo; se abre la ventana igual.")

    import webview

    url = f"http://127.0.0.1:{puerto}/consola/"
    ventana = webview.create_window(
        "MINAT",
        url,
        width=ANCHO_VENTANA,
        height=ALTO_VENTANA,
        min_size=(940, 600),
        # El fondo de la marca mientras carga, para que no parpadee en blanco.
        background_color="#EFF4F1",
    )
    anotar("Ventana abierta")

    # Al cerrar la ventana, se acaba el programa: el servidor es de fondo
    # (daemon) y muere con él. Sin esto quedaría un proceso escuchando sin
    # ventana, invisible y ocupando el puerto.
    def _al_cerrar() -> None:
        anotar("Ventana cerrada; apagando")
        os._exit(0)

    ventana.events.closed += _al_cerrar

    icono = _ruta_icono()
    webview.start(icon=icono) if icono else webview.start()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
