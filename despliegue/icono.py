"""Dibuja el ícono del programa: el quipu de MINAT, en .ico multitamaño.

Un .ico lleva varias resoluciones dentro. Windows toma la que necesita —16
px en la barra de tareas, 256 en el explorador— y si solo hubiera una, la
encoge y sale borrosa. Se dibuja cada tamaño por separado, con el grosor
ajustado a su escala, para que el quipu se lea igual de nítido en los dos.

El quipu es la marca: la barra horizontal (el cordel) y tres cuerdas que
cuelgan con su nudo. El mismo gesto que está en la consola.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

CORDEL = (6, 17, 14)  # el negro verdoso de la tinta
JADE = (13, 107, 87)  # el verde de la acción
PAPEL = (255, 255, 255)


def _dibujar(lado: int) -> Image.Image:
    """El quipu a un tamaño, en un lienzo transparente cuadrado."""
    # Se dibuja al cuádruple y se reduce: los bordes salen suaves sin
    # depender de que la librería tenga antialias para líneas gruesas.
    escala = 4
    n = lado * escala
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    u = n / 54  # el quipu está pensado en una grilla de 54, como en la web
    grueso = max(2, int(3.4 * u))
    borde = max(2, int(3.2 * u))
    radio = 4.6 * u

    def linea(x1, y1, x2, y2, color):
        d.line([(x1 * u, y1 * u), (x2 * u, y2 * u)], fill=color, width=grueso)

    def nudo(cx, cy):
        r = radio
        d.ellipse(
            [(cx * u - r, cy * u - r), (cx * u + r, cy * u + r)],
            fill=PAPEL,
            outline=CORDEL,
            width=borde,
        )

    # El cordel y las tres cuerdas.
    linea(5, 11, 49, 11, CORDEL)
    linea(15, 11, 15, 40, JADE)
    linea(27, 11, 27, 47, JADE)
    linea(39, 11, 39, 33, JADE)
    # Los nudos.
    nudo(15, 27)
    nudo(27, 24)
    nudo(27, 38)
    nudo(39, 27)

    return img.resize((lado, lado), Image.LANCZOS)


def generar(destino: Path) -> Path:
    tamanos = [16, 24, 32, 48, 64, 128, 256]
    base = _dibujar(256)
    base.save(destino, format="ICO", sizes=[(t, t) for t in tamanos])
    return destino


if __name__ == "__main__":
    ruta = Path(__file__).resolve().parent / "minat.ico"
    generar(ruta)
    print("ícono creado:", ruta)
