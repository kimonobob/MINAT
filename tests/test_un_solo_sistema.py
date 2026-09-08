"""Un solo sistema para todos los clientes. Esta prueba lo defiende.

Así mueren las agencias de software: no por falta de clientes, por exceso de
versiones. Un cliente pide algo, se le hace "rapidito" en su copia, y a los
dos años hay veinte ramas. Sale una regla nueva de SUNAT y hay que
aplicarla veinte veces, probarla veinte veces y desplegarla veinte veces —
y el día que aparece un error, nadie sabe en cuáles está.

La decisión ya estaba tomada en el código, en `negocios/modelos.py`:

    El segmento (restaurante, bodega, …) es configuración, no código.
    Si alguna vez hay que bifurcar el código por segmento, algo se hizo mal.

Lo que hace este archivo es volver esa frase **ejecutable**. Una regla que
solo vive en un comentario se rompe el martes que hay prisa; una que rompe
las pruebas, no.

Lo que se prohíbe acá no es personalizar —el sistema tiene que sentirse
hecho para cada local— sino personalizar **en el código**. La carta, el
plano del salón, el logo, la tasa, las series: todo eso son datos de ese
negocio, y ahí sí se puede lo que haga falta.
"""

import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
CODIGO = RAIZ / "app"

# Un RUC de verdad son 11 dígitos que empiezan en 10, 15, 17 o 20.
RUC = re.compile(r"\b(?:10|15|17|20)\d{9}\b")

# Dónde sí puede aparecer un RUC sin que sea una bifurcación por cliente:
# ejemplos para el usuario, marcadores de posición y textos de ayuda.
PERMITIDO = re.compile(
    r"ejemplo|placeholder|hint|<RUC>|20123456789|title=|--ruc",
    re.IGNORECASE,
)


def _archivos_de_codigo():
    for ruta in CODIGO.rglob("*"):
        if ruta.suffix not in (".py", ".html", ".js", ".css"):
            continue
        if "__pycache__" in ruta.parts:
            continue
        yield ruta


def test_ningun_ruc_de_cliente_esta_incrustado_en_el_codigo():
    """El síntoma más claro de que alguien bifurcó por cliente.

    Un `if ruc == "20...":` es el primer paso hacia veinte versiones. Lo que
    tenga de particular un negocio va en su fila de la base, no acá.
    """
    hallazgos = []
    for ruta in _archivos_de_codigo():
        for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            if RUC.search(linea) and not PERMITIDO.search(linea):
                hallazgos.append(f"{ruta.relative_to(RAIZ)}:{numero}: {linea.strip()[:80]}")

    assert not hallazgos, (
        "Hay RUCs incrustados en el código. Lo que distingue a un negocio va "
        "en sus datos, no en una rama del programa:\n  " + "\n  ".join(hallazgos)
    )


def test_el_codigo_no_se_ramifica_por_segmento():
    """MINAT Restaurantes y MINAT Bodega son el mismo programa.

    El segmento define un perfil —qué se le muestra a quién, qué valores
    trae por defecto— y eso se resuelve con datos. Un `if segmento ==` es
    la puerta de entrada a mantener dos productos con una sola persona.
    """
    sospechosas = re.compile(
        r"(if|elif)\s+.*\bsegmento\b\s*(==|!=|in\b)|\bsegmento\s*(==|!=)\s*['\"]"
    )
    hallazgos = []
    for ruta in _archivos_de_codigo():
        for numero, linea in enumerate(ruta.read_text(encoding="utf-8").splitlines(), 1):
            if sospechosas.search(linea):
                hallazgos.append(f"{ruta.relative_to(RAIZ)}:{numero}: {linea.strip()[:80]}")

    assert not hallazgos, (
        "El código se está ramificando por segmento. Si un rubro necesita algo "
        "distinto, que sea un campo de configuración del negocio:\n  " + "\n  ".join(hallazgos)
    )


def test_la_personalizacion_vive_en_datos_del_negocio():
    """Lo que hace que el sistema se sienta hecho para ese local.

    Esta prueba no prohíbe: documenta. Fija dónde se personaliza, para que
    la respuesta a "el cliente quiere X" sea mirar acá antes de escribir
    una línea. Todos estos son columnas del negocio, no ramas del programa.
    """
    from app.negocios.modelos import Negocio

    columnas = set(Negocio.__table__.columns.keys())
    personalizables = {
        "razon_social",
        "nombre_comercial",
        "direccion",
        "segmento",
        "tasa_igv",
        "codigo_establecimiento",
        "certificado_ruta",
    }
    faltantes = personalizables - columnas
    assert not faltantes, f"Se movieron a código campos que eran datos: {faltantes}"


def test_una_sola_version_declarada():
    """La versión sale de un solo sitio.

    Si cada instalación pudiera declarar la suya, el tablero del central
    mostraría números inventados y no habría forma de saber quién está
    atrasado — que es justo lo que hay que saber para no acumular versiones.
    """
    from app.core.config import settings

    assert settings.APP_VERSION
    apariciones = [
        ruta
        for ruta in CODIGO.rglob("*.py")
        if "__pycache__" not in ruta.parts and "APP_VERSION:" in ruta.read_text(encoding="utf-8")
    ]
    assert len(apariciones) == 1, f"La versión se declara en más de un sitio: {apariciones}"
