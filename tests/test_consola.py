"""La consola, que hasta ahora no tenía ninguna red debajo.

El backend tiene cientos de pruebas y no ha fallado. Las fallas que vio el
usuario -«ficha is not defined», el panel del negocio vacío, el aviso de
actualización que no salía, la versión que no se mostraba- estuvieron TODAS
en `app/web/consola/index.html`, que son miles de líneas sin cubrir.

Esto no reemplaza mirar la pantalla, pero atrapa la familia de errores que
más veces se coló: una `{{ referencia }}` en la plantilla que no existe entre
los valores que le pasa el código. Ese error no revienta ruidosamente: deja
un hueco en blanco, o un «Cargando…» eterno, y se descubre en la máquina de
un cliente.
"""

import re
from pathlib import Path

import pytest

CONSOLA = Path("app/web/consola/index.html")

# El archivo son dos mitades: la plantilla (HTML con {{ }}) y, a partir del
# script del motor, el código que produce los valores.
MARCA_CODIGO = '<script type="text/x-dc"'


@pytest.fixture(scope="module")
def partes() -> tuple[str, str]:
    texto = CONSOLA.read_text(encoding="utf-8")
    corte = texto.find(MARCA_CODIGO)
    assert corte > 0, "No encontré dónde empieza el código de la consola."
    return texto[:corte], texto[corte:]


def referencias(html: str) -> set[str]:
    """Las {{ cosas }} de la plantilla que apuntan a un valor.

    Se dejan fuera los literales (`{{ false }}`) y cualquier expresión que no
    sea un nombre o un `objeto.campo`.
    """
    encontradas = set()
    for m in re.finditer(r"\{\{\s*([^}]+?)\s*\}\}", html):
        expresion = m.group(1).strip()
        if expresion in ("true", "false", "null"):
            continue
        if not re.match(r"^[A-Za-z_$][\w$]*(\.[\w$]+)*$", expresion):
            continue
        encontradas.add(expresion)
    return encontradas


def nombres_que_entrega(codigo: str) -> set[str]:
    """Todo lo que el código puede estar poniendo en los valores.

    Se recogen las tres formas que usa el archivo, porque con que falte una
    la prueba empieza a acusar en falso:
      - clave normal:      nombre: loQueSea
      - forma abreviada:   nombre,
      - variable local:    const nombre = ...   (luego va abreviada)
    """
    nombres = set()
    nombres |= set(re.findall(r"(?:^|[,{(])\s*([A-Za-z_$][\w$]*)\s*:", codigo, re.M))
    nombres |= set(re.findall(r"(?:^|[,{])\s*([A-Za-z_$][\w$]*)\s*(?=[,}])", codigo, re.M))
    nombres |= set(re.findall(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)", codigo))
    return nombres


def variables_de_bucle(html: str) -> set[str]:
    """Las que declara cada sc-for; dentro del bucle son válidas."""
    return set(re.findall(r'<sc-for[^>]*\bas="([^"]+)"', html))


def sin_valor(html: str, codigo: str) -> list[str]:
    raices = {r.split(".")[0] for r in referencias(html)}
    conocidos = nombres_que_entrega(codigo) | variables_de_bucle(html)
    return sorted(r for r in raices if r not in conocidos)


# --- las pruebas ----------------------------------------------------------


def test_cada_referencia_de_la_plantilla_tiene_valor(partes):
    """Una {{ referencia }} sin valor no revienta: deja un hueco en blanco."""
    html, codigo = partes
    huerfanas = sin_valor(html, codigo)
    if huerfanas:
        lineas = html.splitlines()
        detalle = []
        for nombre in huerfanas:
            n = next(
                (
                    i + 1
                    for i, ln in enumerate(lineas)
                    if re.search(r"\{\{\s*" + re.escape(nombre) + r"\b", ln)
                ),
                "?",
            )
            detalle.append(f"{nombre} (línea {n})")
        pytest.fail("Referencias sin valor: " + ", ".join(detalle))


def test_el_verificador_de_verdad_detecta_una_referencia_rota(partes):
    """Que la prueba de arriba no sea un adorno que siempre pasa.

    Se le mete una referencia inventada y tiene que cazarla. Sin esto, un
    cambio en los patrones podría dejar la prueba en verde para siempre sin
    que nadie lo note.
    """
    html, codigo = partes
    roto = html + "\n<div>{{ estoNoExisteEnNingunLado }}</div>\n"
    assert "estoNoExisteEnNingunLado" in sin_valor(roto, codigo)


def test_las_etiquetas_del_motor_estan_balanceadas(partes):
    """Un sc-if sin cerrar descuadra todo lo que viene después."""
    html, _ = partes
    for etiqueta in ("sc-if", "sc-for"):
        abre = len(re.findall(rf"<{etiqueta}\b", html))
        cierra = len(re.findall(rf"</{etiqueta}>", html))
        assert abre == cierra, f"{etiqueta}: {abre} abiertas y {cierra} cerradas"


def test_cada_sc_for_declara_su_variable(partes):
    """Un sc-for sin `as` deja el cuerpo sin nombre al que apuntar."""
    html, _ = partes
    for m in re.finditer(r"<sc-for\b[^>]*>", html):
        assert 'as="' in m.group(0), f"sc-for sin `as`: {m.group(0)[:90]}"
        assert 'list="' in m.group(0), f"sc-for sin `list`: {m.group(0)[:90]}"
