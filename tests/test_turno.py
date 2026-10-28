"""Las tareas de fondo corren en un solo proceso a la vez (MIN-08).

Con varios procesos sirviendo la misma instalación, cada uno arrancaba su
reintento, su respaldo y su reportero. Los candados eran de memoria y solo
valían dentro de cada proceso.
"""

import subprocess
import sys
import textwrap
import time

from app.core.turno import Turno


def _tomar_antes_de(turno: Turno, segundos: float) -> bool:
    limite = time.monotonic() + segundos
    while not turno.tomar():
        if time.monotonic() > limite:
            return False
        time.sleep(0.1)
    return True


def test_el_turno_lo_tiene_uno_solo(tmp_path):
    primero, segundo = Turno("respaldo", tmp_path), Turno("respaldo", tmp_path)
    try:
        assert primero.tomar()
        assert primero.tomar(), "pedirlo otra vez no lo pierde"
        assert not segundo.tomar()
    finally:
        primero.soltar()
        segundo.soltar()


def test_al_soltarlo_lo_toma_otro(tmp_path):
    primero, segundo = Turno("reintento", tmp_path), Turno("reintento", tmp_path)
    try:
        assert primero.tomar()
        primero.soltar()
        assert segundo.tomar()
    finally:
        segundo.soltar()


def test_tareas_distintas_no_se_estorban(tmp_path):
    respaldo, reintento = Turno("respaldo", tmp_path), Turno("reintento", tmp_path)
    try:
        assert respaldo.tomar() and reintento.tomar()
    finally:
        respaldo.soltar()
        reintento.soltar()


def test_si_el_otro_proceso_muere_el_turno_queda_libre(tmp_path):
    """El candado es del sistema: un proceso que muere no lo deja tomado.

    Windows lo suelta cuando puede (así documenta LockFileEx), no en el
    instante en que el proceso termina: con la máquina cargada tarda un poco.
    En MINAT eso es tomarlo en la ronda siguiente; acá, reintentar unos
    segundos.
    """
    codigo = textwrap.dedent(
        f"""
        import sys, time
        sys.path.insert(0, {str(__import__("pathlib").Path.cwd())!r})
        from pathlib import Path
        from app.core.turno import Turno
        assert Turno("reportero", Path({str(tmp_path)!r})).tomar()
        print("tomado", flush=True)
        time.sleep(30)
        """
    )
    otro = subprocess.Popen([sys.executable, "-c", codigo], stdout=subprocess.PIPE, text=True)
    try:
        assert otro.stdout.readline().strip() == "tomado"
        aqui = Turno("reportero", tmp_path)
        assert not aqui.tomar(), "mientras el otro vive, es suyo"
        otro.kill()
        otro.wait(timeout=10)
        assert _tomar_antes_de(aqui, 10), "muerto el otro, se puede tomar"
        aqui.soltar()
    finally:
        if otro.poll() is None:
            otro.kill()
