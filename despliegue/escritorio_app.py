"""MINAT como aplicación de escritorio, con su propia ventana.

Sin ventana negra, sin barra de direcciones, sin navegador a la vista: un
ícono «MINAT», se abre una ventana limpia, y adentro está la consola. Para
quien lo usa es una app como cualquier otra — que por dentro sea web no lo
sabe ni le importa, igual que con Spotify o Discord.

Cómo encaja sin reescribir nada:

- El servidor de siempre (uvicorn + la consola web) corre en un HILO de
  fondo, escuchando en 127.0.0.1. Con MINAT_RED_LOCAL además atiende a las
  tablets del local, pero solo por HTTPS (app/core/servidor.py): nunca HTTP
  hacia la red.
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

import html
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
    - **Interfaz del local**: el sistema del negocio viaja dentro del .exe. Se
      copia a `MINAT-datos/interfaz` (persistente, para que el actualizador
      escriba ahí) y se apunta `MINAT_POS_RUTA` a esa carpeta. Si ya había
      una ruta válida configurada, se respeta.
    - **Red del local**: con el sistema del local (el POS del restaurante,
      que se usa desde tablets) y sin que nadie haya decidido otra cosa,
      `MINAT_RED_LOCAL=true`: las tablets entran, siempre por HTTPS.
    - **Modo producción**: la app de escritorio es lo que se instala en un
      local, no un banco de pruebas. Sin decir otra cosa va con
      `APP_ENV=production`: sin depuración, sin el mapa de la API en /docs,
      y sin HTTP desde otros equipos. El ambiente de SUNAT es aparte
      (`SUNAT_ENV`) y no se toca.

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

    if not os.environ.get("APP_ENV") and not valores.get("APP_ENV"):
        cambios["APP_ENV"] = "production"
        anotar("Modo producción fijado para esta instalación")

    pos = os.environ.get("MINAT_POS_RUTA") or valores.get("MINAT_POS_RUTA")
    if not (pos and Path(pos).is_dir()):
        interfaz = datos / "interfaz"
        empaquetada = _ruta_empaquetada("interfaz")
        if empaquetada and not interfaz.exists():
            shutil.copytree(empaquetada, interfaz)
            anotar("Interfaz del local copiada a MINAT-datos/interfaz")
        if interfaz.is_dir():
            cambios["MINAT_POS_RUTA"] = str(interfaz)

    # El sistema del local es el del restaurante: el mozo pide desde la
    # tablet. Si nadie decidió otra cosa, la red del local se abre, siempre
    # por HTTPS; sin esto, al actualizar las tablets se quedaban afuera.
    con_pos = bool(cambios.get("MINAT_POS_RUTA")) or bool(pos and Path(pos).is_dir())
    sin_decidir = not os.environ.get("MINAT_RED_LOCAL") and "MINAT_RED_LOCAL" not in valores
    if con_pos and sin_decidir:
        cambios["MINAT_RED_LOCAL"] = "true"
        anotar("Red del local por HTTPS: el sistema del local usa tablets")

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
    from app.core.migracion import preparar_base

    # Antes era solo crear_tablas: la base quedaba anotada en una revisión
    # vieja para siempre. Ahora se pone al día con copia previa, y si algo
    # falla queda como estaba (app/core/migracion.py).
    resultado = preparar_base()
    if resultado.como != "nada":
        anotar(
            f"Base {resultado.como}: {resultado.antes or 'sin revisión'} -> {resultado.despues}"
            + (f" (copia previa en {resultado.copia})" if resultado.copia else "")
        )
    anotar("Base lista. A la espera de activación si no hay cuentas.")


# --- el servidor, en un hilo de fondo -------------------------------------


def _puertas(puerto: int):
    """Dónde escucha: este equipo siempre, y la red del local si se pidió.

    Antes escuchaba en 0.0.0.0 por HTTP con la idea de que «lo protege el
    login». El login no protege lo que viaja: en el mismo wifi, la
    contraseña, la sesión y la llave de la caja se leían en claro. Ahora la
    red del local se atiende solo por HTTPS, con el certificado propio de
    esta instalación, y solo si `MINAT_RED_LOCAL` está encendido.
    """
    from app.core import servidor
    from app.core.config import settings

    puerto_red = _puerto_libre(settings.MINAT_PUERTO_RED) if settings.MINAT_RED_LOCAL else 0
    return servidor.puertas(
        host="127.0.0.1",
        puerto=puerto,
        red_local=settings.MINAT_RED_LOCAL,
        puerto_red=puerto_red,
    )


def _levantar_servidor(puertas) -> None:
    from app.core import servidor
    from app.main import app

    # log_level alto: los accesos ya no van a una consola, y no tiene sentido
    # llenar el archivo con una línea por cada petición de la propia ventana.
    servidor.servir(app, puertas, log_level="error")


def _esperar_al_servidor(puerto: int, segundos: float = 25) -> bool:
    """Espera a que el servidor responda antes de mostrar la ventana.

    Sin esto, la ventana abriría sobre un servidor que todavía no levanta y
    mostraría un error de conexión — la primera impresión sería «está roto».
    """
    url = f"http://127.0.0.1:{puerto}/api/v1/health"
    limite = time.time() + segundos
    while time.time() < limite:
        try:
            with urllib.request.urlopen(url, timeout=1) as r:  # nosec B310 - url fija a 127.0.0.1
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _dejar_como_conectar(datos: Path, puertas) -> None:
    """Escribe cómo conectar las tablets y celulares del local.

    La IP la asigna el router y cambia; tenerla escrita al lado del programa
    evita andar buscándola en la configuración de Windows cada vez que se
    quiere sumar un equipo.
    """
    from app.core.red import direcciones

    segura = next((p for p in puertas if p.segura), None)
    d = direcciones(
        puertas[0].puerto,
        red_local=segura is not None,
        puerto_red=segura.puerto if segura else None,
    )
    if segura is None:
        lineas = [
            "MINAT ATIENDE SOLO A ESTE EQUIPO",
            "================================",
            "",
            "Para usarlo también desde tablets y celulares del local, pon",
            "MINAT_RED_LOCAL=true en MINAT-datos/.env y vuelve a abrir MINAT.",
            "Las tablets entrarán por HTTPS, cifrado: nunca en claro por el wifi.",
        ]
    elif d["hay_red"]:
        lineas = [
            "CONECTAR OTROS EQUIPOS DEL LOCAL",
            "================================",
            "",
            "Con el mismo wifi, abre en la tablet o el celular:",
            "",
            f"  Caja:     {d['la_red']}/caja/",
            f"  Consola:  {d['la_red']}/consola/",
            "",
            "LA PRIMERA VEZ EN CADA TABLET hay que instalar el certificado de",
            "este equipo, para que la conexión sea privada y el navegador no avise:",
            "",
            f"  1. Abre {d['la_red']}/api/v1/red/confianza.crt",
            "     (el navegador avisa una sola vez: Avanzado > Continuar).",
            "  2. Instálalo como certificado de autoridad (CA):",
            "     Android: Ajustes > Seguridad > Cifrado y credenciales >",
            "              Instalar un certificado > Certificado de CA.",
            "     iPhone/iPad: instala el perfil descargado y luego",
            "              Ajustes > General > Información > Confianza de certificados.",
            "  3. Comprueba que la huella SHA-256 sea:",
            f"     {_huella_de_la_autoridad()}",
            "",
            "No hace falta internet: basta la misma red. Internet solo se",
            "usa cuando MINAT envía un comprobante a SUNAT.",
            "",
            "Si desde otro equipo «no se puede conectar», casi siempre es el",
            "Firewall de Windows: la primera vez pregunta si permites MINAT",
            "en redes privadas. Hay que decir que sí.",
        ]
    else:
        lineas = [
            "Este equipo no está en ninguna red local ahora mismo.",
            "Conéctalo al wifi del local y vuelve a abrir MINAT para que",
            "las tablets y celulares puedan usarlo.",
        ]
    (datos / "COMO-CONECTAR.txt").write_text("\n".join(lineas) + "\n", encoding="utf-8")
    anotar(f"Red local: {d['la_red'] or 'solo este equipo'}")


def _huella_de_la_autoridad() -> str:
    """La huella del certificado de autoridad, para compararla en la tablet."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes

    from app.core import tls_local

    pem = tls_local.certificado_de_la_autoridad()
    if pem is None:
        return "(todavía no se creó)"
    huella = x509.load_pem_x509_certificate(pem).fingerprint(hashes.SHA256()).hex().upper()
    return ":".join(huella[i : i + 2] for i in range(0, len(huella), 2))


def _ruta_icono() -> str | None:
    """El .ico, esté empaquetado o no."""
    if getattr(sys, "frozen", False):
        cand = Path(sys._MEIPASS) / "minat.ico"  # type: ignore[attr-defined]
    else:
        cand = Path(__file__).resolve().parent / "minat.ico"
    return str(cand) if cand.is_file() else None


# --- lo que tiene que salir bien antes de atender --------------------------


def _preparar(datos: Path) -> list[str]:
    """Configura, pone la base al día y revisa lo que no puede faltar.

    Devuelve lo que falló, dicho para quien lo tiene que arreglar. Antes cada
    error se anotaba y se seguía igual: una migración que falló (y se
    deshizo) terminaba con la consola abierta sobre una base vieja, y una
    llave maestra que no se pudo guardar cifraba con una llave que se perdía
    al cerrar (reauditoría, REAUD-02).
    """
    # Antes de tocar la base o el servidor: dejar el .env de esta instalación
    # listo (llave maestra propia, interfaz del local). Esto es lo que hace
    # que funcione recién copiado a otra PC.
    try:
        _configurar_entorno(datos)
    except Exception as error:
        anotar(f"Error configurando el entorno: {error}")
        return [
            f"No se pudo dejar lista la configuración de esta instalación ({error}). "
            f"Revisa que MINAT pueda escribir en {datos}."
        ]

    try:
        _primer_ingreso(datos)
    except Exception as error:
        anotar(f"Error preparando la base: {error}")
        return [f"La base de datos no se pudo poner al día. {error}"]

    from app.core.database import motor
    from app.core.preparacion import bloqueo_de_ambiente, bloqueos_de_arranque

    bloqueos = bloqueos_de_arranque()
    mezcla = bloqueo_de_ambiente(motor)
    if mezcla:
        bloqueos.append(mezcla)
    for bloqueo in bloqueos:
        anotar(f"No listo: {bloqueo.como_texto()}")
    return [bloqueo.como_texto() for bloqueo in bloqueos]


def _pagina_de_bloqueo(datos: Path, problemas: list[str]) -> str:
    """Lo que se ve en vez de la consola cuando MINAT no puede atender."""
    items = "".join(f"<li>{html.escape(p)}</li>" for p in problemas)
    carpeta = html.escape(str(datos))
    return f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<style>
body{{margin:0;background:#E5E7EB;color:#0F172A;font:15px/1.55 Poppins,'Segoe UI',sans-serif}}
header{{background:#1E2A44;color:#fff;padding:22px 28px}}
h1{{margin:0;font-size:21px}}
header p{{margin:6px 0 0;color:#93C5FD}}
main{{padding:22px 28px}}
ul{{background:#fff;border:1px solid #D1D5DB;border-left:5px solid #DC2626;
  padding:14px 18px 14px 34px}}
li{{margin:6px 0}}
code{{background:#fff;border:1px solid #D1D5DB;padding:1px 5px}}
</style></head><body>
<header><h1>MINAT no está listo para atender</h1>
<p>No abrió la consola: emitir así podría dejar comprobantes sin respaldo
o sobre una base a medio actualizar.</p></header>
<main>
<ul>{items}</ul>
<p>Se arregla en el archivo <code>.env</code> de <code>{carpeta}</code>.
Después, vuelve a abrir MINAT.</p>
<p>El detalle quedó en <code>arranque.log</code>, en esa misma carpeta.
Si no sabes qué hacer, llama a soporte de MINAT.</p>
</main></body></html>"""


def _mostrar_bloqueo(datos: Path, problemas: list[str]) -> None:
    """Falla cerrado, pero no en blanco: una ventana que dice qué falta."""
    anotar("MINAT no arranca: " + " | ".join(problemas))
    import webview

    webview.create_window(
        "MINAT no está listo",
        html=_pagina_de_bloqueo(datos, problemas),
        width=780,
        height=560,
        background_color="#E5E7EB",
    )
    icono = _ruta_icono()
    webview.start(icon=icono) if icono else webview.start()


def _mostrar_texto(titulo: str, texto: str) -> None:
    """Una ventana con un informe en texto: el .exe no tiene consola."""
    import webview

    pagina = f"""<!doctype html><html lang="es"><head><meta charset="utf-8">
<style>
body{{margin:0;background:#E5E7EB;color:#0F172A;font:14px/1.5 Poppins,'Segoe UI',sans-serif}}
header{{background:#1E2A44;color:#fff;padding:18px 24px}}
h1{{margin:0;font-size:19px}}
pre{{margin:18px 24px;padding:14px 16px;background:#fff;border:1px solid #D1D5DB;
  white-space:pre-wrap;font:13px/1.55 Consolas,monospace}}
</style></head><body><header><h1>{html.escape(titulo)}</h1></header>
<pre>{html.escape(texto)}</pre></body></html>"""
    webview.create_window(titulo, html=pagina, width=820, height=600, background_color="#E5E7EB")
    icono = _ruta_icono()
    webview.start(icon=icono) if icono else webview.start()


def _restaurar(datos: Path, argumentos: list[str]) -> int:
    """`MINAT.exe --restaurar --desde <carpeta> [--foto <nombre>]`, sin Python.

    Para cuando se perdió la PC del local: se instala MINAT en la nueva, se
    pone en `MINAT-datos/.env` la llave maestra que se guardó al instalar y
    esto trae del respaldo la base, los XML, las constancias y los
    certificados, y adelanta las series. Lo que el primer arranque haya
    creado se aparta en `antes-de-restaurar-<fecha>`; no se borra nada, y el
    `.env` se queda donde está.

    No genera una llave nueva a propósito: con otra llave, la foto cifrada
    de la base y los secretos del negocio no abren.
    """
    import argparse
    import contextlib
    import io

    lector = argparse.ArgumentParser(prog="MINAT.exe --restaurar", add_help=False)
    lector.add_argument("--desde")
    lector.add_argument("--foto")
    opciones, _ = lector.parse_known_args(argumentos)
    llave = os.environ.get("MINAT_LLAVE_MAESTRA") or _leer_env(datos / ".env").get(
        "MINAT_LLAVE_MAESTRA"
    )
    if not opciones.desde:
        texto, codigo = (
            "Falta --desde: la carpeta del respaldo (la de OneDrive, ya sincronizada).\n"
            "Ejemplo: MINAT.exe --restaurar --desde "
            '"C:\\Users\\<usuario>\\OneDrive\\MINAT-respaldo"',
            2,
        )
    elif not llave:
        texto, codigo = (
            f"Falta la llave maestra. Pon en {datos / '.env'} la línea MINAT_LLAVE_MAESTRA=... "
            "que se guardó al instalar, y vuelve a correr esto. Sin ella, la foto de la base y "
            "las claves del negocio no abren.",
            2,
        )
    else:
        from scripts import restaurar as script

        orden = ["--desde", opciones.desde, "--hacia", str(datos), "--reemplazar"]
        if opciones.foto:
            orden += ["--foto", opciones.foto]
        salida = io.StringIO()
        with contextlib.redirect_stdout(salida):
            codigo = script.main(orden)
        texto = salida.getvalue()

    (datos / "RESTAURACION.txt").write_text(texto.rstrip() + "\n", encoding="utf-8")
    anotar(f"--restaurar: código {codigo} (detalle en RESTAURACION.txt)")
    if "--sin-ventana" not in argumentos:
        _mostrar_texto("Restauración de MINAT", texto)
    return codigo


def _proteger_respaldo(datos: Path, argumentos: list[str]) -> int:
    """`MINAT.exe --proteger-respaldo`: cierra la carpeta del respaldo, sin Python.

    Es el arreglo que pide la barrera de producción cuando la carpeta quedó
    abierta a otros usuarios del equipo. Hace lo mismo que
    `python -m scripts.proteger_respaldo --aplicar`: deja entrar solo al
    dueño, a quien corre MINAT, al sistema y a los administradores, y
    conserva las reglas que niegan.
    """
    from app.core import respaldo
    from app.core.config import settings

    if not settings.MINAT_RESPALDO_RUTA:
        texto, codigo = (
            f"No hay MINAT_RESPALDO_RUTA en {datos / '.env'}: primero hay que decir dónde va "
            "el respaldo.",
            2,
        )
    else:
        carpeta = Path(settings.MINAT_RESPALDO_RUTA)
        try:
            respaldo.cerrar_permisos(carpeta)
            otros = respaldo.permisos_abiertos(carpeta)
        except (respaldo.ErrorDeRespaldo, OSError) as error:
            texto, codigo = (f"No se pudo cerrar {carpeta}: {error}", 1)
        else:
            texto, codigo = (
                (
                    f"Listo: a {carpeta} solo entran el dueño, MINAT, el sistema y los "
                    "administradores.",
                    0,
                )
                if not otros
                else (f"Siguen pudiendo entrar: {', '.join(otros)}. Revísalo a mano.", 1)
            )
    anotar("--proteger-respaldo: " + texto)
    if "--sin-ventana" not in argumentos:
        _mostrar_texto("Respaldo de MINAT", texto)
    return codigo


def _revisar_en_segundo_plano(datos: Path) -> None:
    """La revisión completa de la instalación, en cada arranque.

    No bloquea: lo que encuentra (un certificado por vencer, boletas
    atrasadas) se arregla con la consola abierta. Queda en REVISION.txt y
    en arranque.log, para quien da soporte.
    """
    try:
        from scripts.revisar_produccion import informe, revisar_todo

        revision = revisar_todo()
        (datos / "REVISION.txt").write_text(informe(revision), encoding="utf-8")
        anotar(f"Revisión de la instalación: {revision.graves} punto(s) GRAVE (REVISION.txt)")
    except Exception as error:
        anotar(f"No se pudo correr la revisión de la instalación: {error}")


def main(argumentos: list[str] | None = None) -> int:
    global _LOG
    argumentos = sys.argv[1:] if argumentos is None else argumentos
    datos = _preparar_datos()
    # Antes que nada que registre: sin esto, con doble clic el servidor no
    # arranca y la ventana muestra «conexión rechazada».
    _asegurar_salida(datos)
    _LOG = datos / "arranque.log"
    anotar("Arrancando MINAT escritorio")

    if "--restaurar" in argumentos:
        # Antes de preparar nada: preparar generaría una llave y una base
        # nuevas, justo lo que la restauración viene a reemplazar.
        return _restaurar(datos, argumentos)
    if "--proteger-respaldo" in argumentos:
        return _proteger_respaldo(datos, argumentos)

    problemas = _preparar(datos)
    if "--preparar-base" in argumentos:
        # El migrador explícito: deja la base lista (o dice por qué no) y
        # sale, sin ventana ni servidor. Sirve para actualizar y para probar.
        anotar("--preparar-base: " + ("listo" if not problemas else "NO listo"))
        return 1 if problemas else 0
    if problemas:
        _mostrar_bloqueo(datos, problemas)
        return 1

    puerto = _puerto_libre()
    anotar(f"Puerto elegido: {puerto}")
    try:
        puertas = _puertas(puerto)
    except Exception as error:
        # Sin la puerta de la red, MINAT igual sirve a este equipo: mejor la
        # caja de esta PC andando que todo caído por una tablet.
        anotar(f"No se pudo abrir la red del local: {error}")
        from app.core.servidor import Puerta

        puertas = [Puerta("127.0.0.1", puerto)]
    for puerta in puertas:
        anotar(f"Escuchando en {puerta.direccion}")
    _dejar_como_conectar(datos, puertas)

    hilo = threading.Thread(target=_levantar_servidor, args=(puertas,), daemon=True)
    hilo.start()

    if not _esperar_al_servidor(puerto):
        anotar("El servidor no respondió a tiempo; se abre la ventana igual.")
    threading.Thread(target=_revisar_en_segundo_plano, args=(datos,), daemon=True).start()

    import webview

    url = f"http://127.0.0.1:{puerto}/consola/"
    ventana = webview.create_window(
        "MINAT",
        url,
        width=ANCHO_VENTANA,
        height=ALTO_VENTANA,
        min_size=(940, 600),
        # El fondo de la marca mientras carga, para que no parpadee en blanco.
        background_color="#E5E7EB",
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
