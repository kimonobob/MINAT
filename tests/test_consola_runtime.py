"""La consola ejecutada de verdad, no leída con expresiones regulares.

`test_consola.py` revisa el texto del archivo. Esto va un paso más allá:
carga la clase en Node, le pone cada pantalla y **llama a renderVals()**.
Ahí es donde vivían las fallas que llegaron hasta la máquina del usuario:
un «ficha is not defined» no se ve mirando el HTML, se ve al ejecutarlo.

Node no es un requisito para trabajar en el backend, así que si no está la
prueba se salta en vez de fallar. En una máquina con Node -la de desarrollo-
corre siempre.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ARNES = Path("tests/consola_arnes.mjs")
CONSOLA = Path("app/web/consola/index.html")

node = shutil.which("node")
sin_node = pytest.mark.skipif(node is None, reason="No hay Node en esta máquina.")


@pytest.fixture(scope="module")
def reporte() -> dict:
    salida = subprocess.run(
        [node, str(ARNES), str(CONSOLA)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert salida.returncode == 0, f"El arnés no corrió:\n{salida.stderr[:2000]}"
    return json.loads(salida.stdout)


@sin_node
def test_el_codigo_de_la_consola_es_javascript_valido(reporte):
    """Un error de sintaxis deja la consola en blanco, sin más aviso."""
    assert reporte["error"] is None, reporte["error"]


@sin_node
def test_cada_pantalla_renderiza_sin_reventar(reporte):
    """El error que más caro salió: renderVals() lanzando en una pantalla.

    No basta con que compile. Cada pantalla arma sus valores por un camino
    distinto, y una que reviente se lleva la consola entera.
    """
    rotas = {p: v["error"] for p, v in reporte["pantallas"].items() if not v["ok"]}
    assert not rotas, "Pantallas que revientan: " + json.dumps(rotas, ensure_ascii=False)


@sin_node
def test_se_probaron_todas_las_pantallas(reporte):
    """Que la prueba de arriba no pase por no haber probado nada."""
    assert len(reporte["pantallas"]) >= 13, reporte["pantallas"].keys()


@sin_node
def test_cada_referencia_existe_en_los_valores_reales(reporte):
    """Una {{ referencia }} sin valor no avisa: deja un hueco en blanco."""
    assert not reporte["sinClave"], "Sin valor: " + ", ".join(reporte["sinClave"])
    assert reporte["referencias"] > 500, "¿Se leyeron las referencias?"


@sin_node
def test_toda_pantalla_alcanzable_tiene_titulo(reporte):
    """Sin título, `titulos[S][0]` lanza y la consola queda EN BLANCO.

    Es la trampa de agregar una entrada al menú y olvidar su título: no
    falla al guardar ni al compilar, falla al entrar.
    """
    assert not reporte["sinTitulo"], "Pantallas sin título: " + ", ".join(reporte["sinTitulo"])
