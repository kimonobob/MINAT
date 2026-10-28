"""Cuánto tarda MINAT en emitir con varias cajas a la vez (REAUD-08).

    python -m scripts.medir_carga
    python -m scripts.medir_carga --niveles 1 5 10 --rondas 3 --sostenido 60

Todo pasa en una carpeta temporal que se borra al terminar: una base nueva,
un negocio de prueba con un certificado autofirmado hecho en el momento, una
llave maestra que no protege nada y SUNAT simulada (SUNAT_ENV=simulado), que
no sale a la red. MINAT corre con uvicorn, por TCP en 127.0.0.1, en otro
proceso. No toca la base, el almacén ni el respaldo de verdad, y no habla con
SUNAT: no es una prueba contra beta.

Este proceso nunca importa `app`: la preparación y el servidor corren en
procesos aparte, dentro de la carpeta temporal (sin el .env del proyecto) y
sin las variables MINAT_*, SUNAT_*... de quien lo corre. Así no hay forma de
que una base ya abierta, la de verdad, reciba el negocio de prueba.

Cada petición emite una boleta distinta, firmada. Al final se cuenta en la
base que haya un comprobante por cada boleta pedida y que los correlativos no
se repitan ni salten. El informe queda en docs/analisis/carga-AAAA-MM-DD.md.

Lo que no mide: cuánto tarda SUNAT (la simulada contesta al instante), la
impresora, la red del local ni días de uso seguido.
"""

from __future__ import annotations

import argparse
import base64
import contextlib
import itertools
import os
import platform
import secrets
import shutil
import signal
import socket
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import httpx
from cryptography.fernet import Fernet

RAIZ = Path(__file__).resolve().parent.parent
CARPETA = RAIZ / "docs" / "analisis"
RUC = "20123456789"  # el ficticio de las pruebas
ENVIAR = "/api/v1/tributacion/enviar"

# Los ajustes de MINAT empiezan así (app/core/config.py). Ninguno pasa de
# quien corre la medición a los procesos medidos.
_DE_MINAT = ("MINAT_", "SUNAT_", "APP_", "CERTIFICATE_", "DATABASE_")

# El servidor medido anota su propio pid: en Windows el python.exe de un
# venv es un lanzador que corre el intérprete en un proceso hijo, y medir el
# pid de Popen sería medir el lanzador.
ARRANQUE = (
    "import os, sys, uvicorn\n"
    "open('pid', 'w').write(str(os.getpid()))\n"
    "uvicorn.run('app.main:app', host='127.0.0.1', port=int(sys.argv[1]),"
    " log_level='warning', access_log=False)\n"
)


def _entorno(carpeta: Path) -> dict[str, str]:
    """El entorno de los procesos medidos: el del sistema, sin nada de MINAT, más esto."""
    limpio = {k: v for k, v in os.environ.items() if not k.upper().startswith(_DE_MINAT)}
    return {
        **limpio,
        "APP_ENV": "development",
        "SUNAT_ENV": "simulado",
        "DATABASE_URL": f"sqlite:///{(carpeta / 'data' / 'minat.db').as_posix()}",
        "MINAT_ALMACEN": str(carpeta / "storage"),
        "MINAT_RESPALDO_RUTA": "",
        "MINAT_LLAVE_MAESTRA": Fernet.generate_key().decode(),
        "MINAT_RED_LOCAL": "false",
        "PYTHONPATH": str(RAIZ),
        # Si algo intentara salir a internet, chocaría con un proxy que no existe.
        "HTTP_PROXY": "http://127.0.0.1:9",
        "HTTPS_PROXY": "http://127.0.0.1:9",
        "NO_PROXY": "127.0.0.1",
    }


def preparar() -> None:
    """La base y el negocio de prueba, con su certificado (en el proceso de preparación).

    Corre con la carpeta temporal como carpeta actual y deja ahí la llave del
    API, en el archivo `llave`, que se borra con la carpeta.
    """
    from sqlalchemy.orm import Session

    from app.core.database import crear_tablas, motor
    from app.negocios.alta import guardar_certificado, revisar_certificado
    from app.negocios.servicio import crear_negocio
    from scripts.certificado_pruebas import crear_certificado_autofirmado

    crear_tablas()
    clave = secrets.token_urlsafe(12)
    pfx = crear_certificado_autofirmado(ruc=RUC, password=clave)
    revisado = revisar_certificado(base64.b64encode(pfx).decode(), clave, RUC)
    with Session(motor) as sesion:
        creado = crear_negocio(
            sesion,
            ruc=RUC,
            razon_social="NEGOCIO DE MEDICION SAC",
            direccion="Jr. Prueba 1",
            ubigeo="210101",
            departamento="PUNO",
            provincia="PUNO",
            distrito="PUNO",
        )
        creado.negocio.certificado_ruta = str(guardar_certificado(revisado, RUC))
        creado.negocio.certificado_password = clave
        sesion.commit()
        Path("llave").write_text(creado.llave, encoding="utf-8")


def _puerto_libre() -> int:
    with socket.socket() as prueba:
        prueba.bind(("127.0.0.1", 0))
        return prueba.getsockname()[1]


def _esperar(url: str, segundos: float = 60) -> None:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(f"{url}/api/v1/health", timeout=2, trust_env=False).status_code == 200:
                return
        time.sleep(0.25)
    raise RuntimeError(f"MINAT no arrancó en {segundos:.0f} s")


def _recursos(pid: int) -> dict | None:
    """Memoria (actual y pico, MB) y CPU usada (s) del servidor. Solo Windows."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class Memoria(ctypes.Structure):
        _fields_ = (
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        )

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.K32GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(Memoria),
        wintypes.DWORD,
    ]
    kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    consultar = 0x1000 | 0x0010  # PROCESS_QUERY_LIMITED_INFORMATION | PROCESS_VM_READ
    proceso = kernel32.OpenProcess(consultar, False, pid)
    if not proceso:
        return None
    try:
        memoria = Memoria(cb=ctypes.sizeof(Memoria))
        tiempos = [wintypes.FILETIME() for _ in range(4)]
        if not kernel32.K32GetProcessMemoryInfo(proceso, ctypes.byref(memoria), memoria.cb):
            return None
        if not kernel32.GetProcessTimes(proceso, *(ctypes.byref(t) for t in tiempos)):
            return None
    finally:
        kernel32.CloseHandle(proceso)

    def segundos(t: wintypes.FILETIME) -> float:
        return ((t.dwHighDateTime << 32) | t.dwLowDateTime) / 10_000_000

    return {
        "mb": memoria.WorkingSetSize / 2**20,
        "pico_mb": memoria.PeakWorkingSetSize / 2**20,
        "cpu_s": segundos(tiempos[2]) + segundos(tiempos[3]),
    }


def _boleta(numero: int) -> dict:
    return {
        "tipo": "03",
        "serie": "B001",
        "moneda": "PEN",
        "referencia_externa": f"medicion-V{numero}",
        "cliente": {
            "tipo_documento": "1",
            "numero_documento": "12345678",
            "nombre_razon_social": "Cliente General",
        },
        "items": [
            {
                "codigo": "P001",
                "descripcion": "Lomo Saltado",
                "unidad_medida": "NIU",
                "cantidad": "1",
                "precio_unitario": "118.00",
                "afectacion_igv": "10",
            }
        ],
    }


def _cliente(url: str, llave: str) -> httpx.Client:
    # trust_env=False: un proxy del sistema no se mete entre la medición y 127.0.0.1.
    return httpx.Client(
        base_url=url,
        headers={"Authorization": f"Bearer {llave}"},
        timeout=120,
        trust_env=False,
    )


def _ronda(url: str, llave: str, simultaneas: int, numeros) -> list[tuple[float, int]]:
    """`simultaneas` cajas aprietan "emitir" en el mismo instante."""
    barrera = threading.Barrier(simultaneas)

    def una(_: int) -> tuple[float, int]:
        cuerpo = _boleta(next(numeros))
        with _cliente(url, llave) as cliente:
            cliente.get("/api/v1/health")  # la conexión ya abierta, como la de una tablet
            barrera.wait(timeout=60)
            inicio = time.perf_counter()
            respuesta = cliente.post(ENVIAR, json=cuerpo)
            return time.perf_counter() - inicio, respuesta.status_code

    with ThreadPoolExecutor(simultaneas) as hilos:
        return list(hilos.map(una, range(simultaneas)))


def _sostenido(
    url: str, llave: str, cajas: int, segundos: float, numeros
) -> list[tuple[float, int]]:
    """`cajas` cajas emitiendo una tras otra, sin pausa, durante `segundos`."""
    limite = time.monotonic() + segundos

    def caja(_: int) -> list[tuple[float, int]]:
        propias = []
        with _cliente(url, llave) as cliente:
            while time.monotonic() < limite:
                cuerpo = _boleta(next(numeros))
                inicio = time.perf_counter()
                respuesta = cliente.post(ENVIAR, json=cuerpo)
                propias.append((time.perf_counter() - inicio, respuesta.status_code))
        return propias

    with ThreadPoolExecutor(cajas) as hilos:
        return [r for propias in hilos.map(caja, range(cajas)) for r in propias]


def _resumen(resultados: list[tuple[float, int]], duracion: float) -> dict:
    ms = sorted(t * 1000 for t, _ in resultados)
    if len(ms) == 1:
        p95 = p99 = ms[0]
    else:
        cortes = statistics.quantiles(ms, n=100, method="inclusive")
        p95, p99 = cortes[94], cortes[98]
    return {
        "peticiones": len(resultados),
        "errores": sum(1 for _, codigo in resultados if codigo != 200),
        "por_segundo": len(resultados) / duracion,
        "p50": statistics.median(ms),
        "p95": p95,
        "p99": p99,
        "max": ms[-1],
    }


def _en_la_base(archivo: Path) -> dict:
    """Lo que quedó registrado: cuántos, en qué estado y si la serie quedó corrida."""
    with contextlib.closing(sqlite3.connect(archivo)) as conexion:
        filas = conexion.execute("SELECT numero, estado FROM comprobantes").fetchall()
    numeros = sorted(numero for numero, _ in filas)
    return {
        "total": len(filas),
        "estados": dict(Counter(estado for _, estado in filas)),
        "repetidos": len(numeros) - len(set(numeros)),
        "corridos": numeros == list(range(1, len(numeros) + 1)),
    }


def _apagar(servidor: subprocess.Popen, pid: int | None) -> None:
    """Primero el intérprete que atiende: sigue vivo, así que ese pid es suyo.

    El lanzador del venv termina cuando termina él.
    """
    with contextlib.suppress(OSError):
        if pid is not None:
            os.kill(pid, signal.SIGTERM)
        else:
            servidor.terminate()
    try:
        servidor.wait(timeout=15)
    except subprocess.TimeoutExpired:
        servidor.kill()
        servidor.wait(timeout=15)


def _borrar(carpeta: Path) -> None:
    # Windows suelta los archivos de un proceso que terminó un instante después.
    for _ in range(20):
        shutil.rmtree(carpeta, ignore_errors=True)
        if not carpeta.exists():
            return
        time.sleep(0.25)


def medir(niveles: list[int], rondas: int, sostenido: float, cajas_sostenidas: int) -> dict:
    carpeta = Path(tempfile.mkdtemp(prefix="minat-carga-"))
    entorno = _entorno(carpeta)
    servidor = None
    pid = None
    bitacora = None
    try:
        (carpeta / "data").mkdir()
        preparacion = subprocess.run(  # nosec B603 - el intérprete actual, sin shell
            [sys.executable, "-m", "scripts.medir_carga", "--preparar"],
            cwd=carpeta,
            env=entorno,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if preparacion.returncode != 0:
            raise RuntimeError(f"No se pudo preparar el negocio:\n{preparacion.stderr[-2000:]}")
        llave = (carpeta / "llave").read_text(encoding="utf-8")

        puerto = _puerto_libre()
        url = f"http://127.0.0.1:{puerto}"
        bitacora = (carpeta / "servidor.log").open("w", encoding="utf-8")
        servidor = subprocess.Popen(  # nosec B603 - el intérprete actual, sin shell
            [sys.executable, "-c", ARRANQUE, str(puerto)],
            cwd=carpeta,
            env=entorno,
            stdout=bitacora,
            stderr=subprocess.STDOUT,
        )
        try:
            _esperar(url)
        except RuntimeError as error:
            bitacora.flush()
            salida = (carpeta / "servidor.log").read_text(encoding="utf-8", errors="replace")
            raise RuntimeError(f"{error}:\n{salida[-2000:]}") from error
        pid = int((carpeta / "pid").read_text())

        numeros = itertools.count(1)
        _ronda(url, llave, 1, numeros)  # la primera carga módulos y caches: no cuenta
        reposo = _recursos(pid)

        por_nivel = []
        for simultaneas in niveles:
            resultados = []
            inicio = time.perf_counter()
            for _ in range(rondas):
                resultados += _ronda(url, llave, simultaneas, numeros)
            por_nivel.append(
                {"simultaneas": simultaneas, **_resumen(resultados, time.perf_counter() - inicio)}
            )
        tras_rafagas = _recursos(pid)

        seguido = None
        if sostenido > 0:
            resultados = _sostenido(url, llave, cajas_sostenidas, sostenido, numeros)
            seguido = {
                "cajas": cajas_sostenidas,
                "segundos": sostenido,
                **_resumen(resultados, sostenido),
            }
        al_final = _recursos(pid)

        return {
            "carpeta": str(carpeta),
            "niveles": por_nivel,
            "sostenido": seguido,
            "recursos": {"reposo": reposo, "tras_rafagas": tras_rafagas, "al_final": al_final},
            # Incluye la de calentamiento: se cuenta en la base, no en las tablas.
            "pedidas": next(numeros) - 1,
            "base": _en_la_base(carpeta / "data" / "minat.db"),
        }
    finally:
        if servidor is not None:
            _apagar(servidor, pid)
        if bitacora is not None:
            bitacora.close()
        _borrar(carpeta)


def informe(resultado: dict, rondas: int) -> str:
    hoy = date.today().isoformat()
    base = resultado["base"]
    lineas = [
        f"# Carga de MINAT, {hoy}",
        "",
        "Generado con `python -m scripts.medir_carga`. MINAT con uvicorn por TCP en "
        "127.0.0.1, en otro proceso, sobre una base y un almacén temporales que se borraron "
        "al terminar; un negocio de prueba con certificado autofirmado y SUNAT simulada "
        "(no sale a la red). Cada petición emite y firma una boleta distinta.",
        "",
        f"Equipo: {platform.system()} {platform.release()}, Python "
        f"{platform.python_version()}, {os.cpu_count()} procesadores lógicos.",
        "",
        f"## Cajas que emiten en el mismo instante ({rondas} {'ronda' if rondas == 1 else 'rondas'}"
        " por nivel)",
        "",
        "| A la vez | Peticiones | p50 | p95 | p99 | Máximo | Errores | Por segundo |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for n in resultado["niveles"]:
        lineas.append(
            f"| {n['simultaneas']} | {n['peticiones']} | {n['p50']:.0f} ms | {n['p95']:.0f} ms "
            f"| {n['p99']:.0f} ms | {n['max']:.0f} ms | {n['errores']} | {n['por_segundo']:.1f} |"
        )
    seguido = resultado["sostenido"]
    if seguido:
        lineas += [
            "",
            f"## {seguido['cajas']} cajas emitiendo sin pausa durante {seguido['segundos']:.0f} s",
            "",
            f"{seguido['peticiones']} boletas, {seguido['errores']} errores, "
            f"{seguido['por_segundo']:.1f} por segundo. p50 {seguido['p50']:.0f} ms, "
            f"p95 {seguido['p95']:.0f} ms, p99 {seguido['p99']:.0f} ms, "
            f"máximo {seguido['max']:.0f} ms. Un local real emite muy por debajo de esto: "
            "sirve para ver si la memoria crece o algo se traba con el uso seguido.",
        ]
    recursos = resultado["recursos"]
    if recursos["al_final"]:
        lineas += ["", "## Memoria y CPU del servidor", ""]
        for etiqueta, clave in (
            ("En reposo, tras la primera boleta", "reposo"),
            ("Después de las ráfagas", "tras_rafagas"),
            ("Al final", "al_final"),
        ):
            r = recursos[clave]
            lineas.append(
                f"- {etiqueta}: {r['mb']:.0f} MB en uso (pico {r['pico_mb']:.0f} MB), "
                f"{r['cpu_s']:.1f} s de CPU acumulados."
            )
    estados = ", ".join(f"{e} {c}" for e, c in sorted(base["estados"].items()))
    corrida = "La serie quedó corrida, sin saltos." if base["corridos"] else "**Hay saltos.**"
    lineas += [
        "",
        "## En la base",
        "",
        f"{base['total']} comprobantes registrados para {resultado['pedidas']} boletas pedidas "
        f"(estados: {estados}). Números repetidos: {base['repetidos']}. {corrida}",
        "",
        "## Lo que esto no mide",
        "",
        "Cuánto tarda SUNAT (la simulada contesta al instante; la de verdad suma su demora a "
        "cada boleta, hasta el límite de espera configurado), la impresora, la red del local, "
        "PostgreSQL ni días de uso seguido. No es un compromiso de capacidad.",
        "",
    ]
    return "\n".join(lineas)


def bien(resultado: dict) -> bool:
    """Sin errores, un comprobante por boleta pedida, sin repetidos ni saltos."""
    errores = sum(n["errores"] for n in resultado["niveles"])
    if resultado["sostenido"]:
        errores += resultado["sostenido"]["errores"]
    base = resultado["base"]
    return (
        errores == 0
        and base["total"] == resultado["pedidas"]
        and base["repetidos"] == 0
        and base["corridos"]
    )


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description="Mide la emisión con varias cajas a la vez")
    lector.add_argument("--niveles", type=int, nargs="+", default=[1, 3, 5, 10, 20])
    lector.add_argument("--rondas", type=int, default=3)
    lector.add_argument("--sostenido", type=float, default=60, help="segundos; 0 para saltarlo")
    lector.add_argument("--cajas", type=int, default=5, help="cajas en la prueba sostenida")
    lector.add_argument("--preparar", action="store_true", help=argparse.SUPPRESS)
    args = lector.parse_args(argumentos)

    if args.preparar:
        preparar()
        return 0

    resultado = medir(args.niveles, args.rondas, args.sostenido, args.cajas)
    CARPETA.mkdir(parents=True, exist_ok=True)
    destino = CARPETA / f"carga-{date.today().isoformat()}.md"
    destino.write_text(informe(resultado, args.rondas), encoding="utf-8")
    print(f"Informe: {destino.relative_to(RAIZ)}")
    if bien(resultado):
        print("  Sin errores, sin números repetidos ni saltos.")
        return 0
    print("  FALLA: ver el informe.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
