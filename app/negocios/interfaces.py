"""El catálogo de interfaces que MINAT le puede enlazar a un negocio.

Una "interfaz" es el sistema que el equipo de MINAT diseña para un tipo de
negocio -su caja, su cocina, su salón- y que luego se le ENLAZA a un
negocio concreto. El dueño entra a MINAT y abre la suya, ya con el nombre
de su local puesto; no elige de un menú ni la arma él.

Hoy hay una: `restaurante`, que es el sistema del negocio tal cual, servido
desde `/local` (la carpeta que apunta `MINAT_POS_RUTA`). Cuando el equipo
diseñe otra -una bodega, una farmacia- se agrega aquí una entrada más y
queda disponible para asignar, sin tocar nada del resto.

El catálogo es de solo lectura y vive en código a propósito: son productos
que construye MINAT, no datos que edite un negocio. Lo que sí es dato -qué
paquete tiene cada negocio- va en la columna `Negocio.interfaz`.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Pantalla:
    """Una de las pantallas que abre una interfaz (caja, cocina, salón...)."""

    clave: str
    titulo: str
    descripcion: str
    archivo: str  # ruta relativa dentro de la carpeta servida en /local


@dataclass(frozen=True)
class Interfaz:
    """Un paquete de interfaz del catálogo de MINAT."""

    clave: str
    nombre: str
    descripcion: str
    base: str  # dónde vive servida: "/local" (el POS del local, mismo origen)
    pantallas: tuple[Pantalla, ...]


# El catálogo. Una entrada por producto que MINAT ofrece.
CATALOGO: dict[str, Interfaz] = {
    "restaurante": Interfaz(
        clave="restaurante",
        nombre="Restaurante (salón, cocina y caja)",
        descripcion=(
            "El sistema completo para atender en mesa: el mozo toma el pedido "
            "desde la tablet, la cocina ve la comanda, y la caja cobra e "
            "imprime la boleta emitida por MINAT."
        ),
        base="/local",
        pantallas=(
            Pantalla(
                clave="caja",
                titulo="Caja",
                descripcion="Cobra e imprime la boleta. Emite a SUNAT por MINAT.",
                archivo="caja.html",
            ),
            Pantalla(
                clave="cocina",
                titulo="Cocina",
                descripcion="Las comandas que van entrando, por mesa.",
                archivo="cocina.html",
            ),
            Pantalla(
                clave="mozo",
                titulo="Salón (mozo)",
                descripcion="Toma el pedido en la mesa desde el celular o la tablet.",
                archivo="mozo.html",
            ),
            Pantalla(
                clave="admin",
                titulo="Administración",
                descripcion="La carta, los precios y la configuración del local.",
                archivo="admin.html",
            ),
        ),
    ),
}


def existe(clave: str | None) -> bool:
    """¿Es una interfaz del catálogo? (None y '' no lo son)."""
    return bool(clave) and clave in CATALOGO


def obtener(clave: str | None) -> Interfaz | None:
    """La interfaz por su clave, o None si no está enlazada / no existe."""
    if not clave:
        return None
    return CATALOGO.get(clave)


def catalogo() -> list[Interfaz]:
    """Todas las interfaces del catálogo, para el selector de la consola."""
    return list(CATALOGO.values())


def como_dict(interfaz: Interfaz | None) -> dict | None:
    """La interfaz en forma de dict, para la consola. Sin secretos.

    No lleva llaves ni enlaces con la llave dentro: solo qué es y qué
    pantallas trae. La conexión con la llave se pide aparte, autenticada.
    """
    if interfaz is None:
        return None
    return {
        "clave": interfaz.clave,
        "nombre": interfaz.nombre,
        "descripcion": interfaz.descripcion,
        "base": interfaz.base,
        "pantallas": [
            {
                "clave": p.clave,
                "titulo": p.titulo,
                "descripcion": p.descripcion,
                "archivo": p.archivo,
            }
            for p in interfaz.pantallas
        ],
    }


__all__ = [
    "CATALOGO",
    "Interfaz",
    "Pantalla",
    "catalogo",
    "como_dict",
    "existe",
    "obtener",
]
