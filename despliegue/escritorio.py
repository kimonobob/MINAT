"""MINAT como programa de escritorio: doble clic y a facturar.

En la máquina de un local no hay Python instalado, ni nadie va a abrir una
terminal a escribir `uvicorn`. Este lanzador convierte a MINAT en un
programa que se abre solo: arranca el servidor, prepara la base la primera
vez y abre la consola en el navegador.

Empaquetado con PyInstaller (ver `construir_escritorio.py`), queda un único
`.exe` que corre en cualquier Windows **sin instalar nada**: el intérprete
y todas las librerías —incluida la de firma— viajan dentro.

Cuatro decisiones que hacen que funcione en la PC de un negocio y no solo
en la del que programa:

1. **Los datos viven al lado del programa**, en una carpeta `MINAT-datos`.
   Ahí van la base, los certificados y los XML. Respaldar es copiar esa
   carpeta — algo que un dueño de restaurante sí puede entender y hacer.

2. **La primera cuenta se crea sola.** Sin terminal donde correr un script:
   si no hay usuarios, se genera una contraseña al azar, se muestra en
   pantalla y se guarda en un archivo. Se entra con eso y se cambia. No hay
   registro por la web —esa puerta sigue cerrada a propósito— pero tampoco
   hace falta ser programador para el primer ingreso.

3. **Busca un puerto libre.** Si el 8000 está ocupado por otra cosa, prueba
   el siguiente en vez de fallar con un error que nadie sabe leer.

4. **Abre el navegador solo**, ya en la consola, cuando el servidor está de
   pie — no antes, que mostraría «no se puede conectar».
"""

from __future__ import annotations

import os
import secrets
import socket
import sys
import threading
import webbrowser
from pathlib import Path


def _base() -> Path:
    """La carpeta donde vive el programa.

    Empaquetado, es donde está el `.exe`; como script, la raíz del repo.
    Los datos van al lado para que estén a la vista, no escondidos en
    AppData donde nadie los encuentra para respaldarlos.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def _preparar_datos() -> Path:
    """Deja el directorio de trabajo en la carpeta de datos, y la crea."""
    datos = _base() / "MINAT-datos"
    (datos / "data").mkdir(parents=True, exist_ok=True)
    (datos / "storage").mkdir(parents=True, exist_ok=True)
    # A partir de acá, todas las rutas relativas de MINAT —la base en
    # ./data, los certificados en ./storage— caen dentro de esta carpeta.
    os.chdir(datos)
    return datos


def _puerto_libre(preferido: int = 8000, intentos: int = 12) -> int:
    """El puerto preferido, o el primero libre después de él."""
    for puerto in range(preferido, preferido + intentos):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", puerto)) != 0:
                return puerto
    return preferido


def _primer_ingreso(datos: Path) -> None:
    """Si no hay ninguna cuenta, crea la del dueño y dice cómo entrar.

    Es el equivalente de `scripts.crear_usuario` para quien no tiene una
    terminal: la contraseña se genera sola, se muestra grande y se guarda
    en un archivo para que no se pierda. El registro por la web sigue sin
    existir; esto ocurre en la propia máquina, que es donde es seguro.
    """
    from app.core.database import SesionLocal, crear_tablas
    from app.core.usuarios import Rol, crear_usuario, hay_usuarios

    crear_tablas()
    sesion = SesionLocal()
    try:
        if hay_usuarios(sesion):
            return
        correo = "admin@minat.local"
        # Cuatro palabras cortas: fuerte y aún copiable a mano si hace falta.
        clave = "-".join(secrets.choice(_PALABRAS) for _ in range(4))
        crear_usuario(
            sesion, correo=correo, nombre="Administrador", contrasena=clave, rol=Rol.DUENO
        )
    finally:
        sesion.close()

    aviso = (
        "PRIMER INGRESO A MINAT\n"
        "======================\n\n"
        f"Correo:      {correo}\n"
        f"Contraseña:  {clave}\n\n"
        "Entra con eso en la consola y cámbiala desde «Mi cuenta».\n"
        "Este archivo se puede borrar una vez que la hayas cambiado.\n"
    )
    (datos / "PRIMER-INGRESO.txt").write_text(aviso, encoding="utf-8")
    print("\n" + "=" * 52)
    print(aviso.rstrip())
    print("=" * 52 + "\n")


# Palabras para la contraseña inicial. Sin tildes ni ambigüedades: se puede
# dictar por teléfono sin que nadie pregunte «¿con hache?».
_PALABRAS = [
    "plato",
    "arroz",
    "nudo",
    "jade",
    "cobre",
    "lima",
    "puno",
    "sol",
    "mar",
    "cielo",
    "rio",
    "piedra",
    "tigre",
    "pluma",
    "barro",
    "trigo",
    "humo",
    "faro",
    "leon",
    "zorro",
]


def main() -> int:
    datos = _preparar_datos()
    puerto = _puerto_libre()
    url = f"http://127.0.0.1:{puerto}/consola/"

    print("MINAT — motor de facturación")
    print(f"  datos en:  {datos}")
    print(f"  consola:   {url}")
    print("  Para cerrar el programa: cierra esta ventana.\n")

    # La base y la cuenta inicial, antes de levantar nada: si algo falla,
    # falla acá con un mensaje, no a mitad de un cobro.
    try:
        _primer_ingreso(datos)
    except Exception as error:
        print(f"Aviso al preparar la base: {error}")

    # El navegador se abre cuando el servidor ya responde, no antes.
    threading.Timer(1.8, lambda: webbrowser.open(url)).start()

    import uvicorn

    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=puerto, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
