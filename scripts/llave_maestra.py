"""Genera la llave maestra con la que MINAT cifra los secretos de los negocios.

    python -m scripts.llave_maestra

Va en el ENTORNO del servidor —variable de entorno o gestor de secretos—,
nunca en la base de datos y nunca en el repositorio. Ese es el punto: lo
que abre los secretos no puede viajar con los secretos.

Si se pierde, los datos cifrados con ella **no se recuperan**: hay que
volver a cargar la contraseña de cada certificado a mano. Guárdala como
guardarías la llave de la caja fuerte del local.
"""

from app.core.secretos import generar_llave_maestra


def main() -> None:
    print("Llave maestra nueva. Ponla en el .env del servidor:")
    print()
    print(f"  MINAT_LLAVE_MAESTRA={generar_llave_maestra()}")
    print()
    print("Si se pierde, lo cifrado con ella no se recupera.")


if __name__ == "__main__":
    main()
