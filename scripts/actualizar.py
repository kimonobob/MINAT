"""Actualiza esta instalación a la última versión del sistema.

    python -m scripts.actualizar            # dice qué haría
    python -m scripts.actualizar --aplicar  # lo hace

Existe por una razón que no es comodidad: **cuando actualizar duele, no se
actualiza**, y a los seis meses hay veinte locales con versiones distintas.
Eso no es un problema de disciplina, es un problema de fricción. Esto quita
la fricción.

Qué hace, en orden:

1. Comprueba que no haya cambios locales sin guardar. Si alguien editó algo
   en la máquina del cliente, se detiene: eso es exactamente la bifurcación
   que hay que evitar, y borrarla en silencio sería peor.
2. Trae la versión nueva y actualiza dependencias.
3. Aplica las migraciones pendientes (`alembic upgrade head`).
4. Corre la revisión de instalación.

No reinicia el servicio: eso lo hace quien lo supervisa (systemd, la tarea
de Windows). Reiniciar a mitad de un almuerzo deja al local sin cobrar.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent


def correr(orden: list[str], aplicar: bool) -> tuple[int, str]:
    if not aplicar:
        print(f"  (simulacro) {' '.join(orden)}")
        return 0, ""
    proceso = subprocess.run(orden, cwd=RAIZ, capture_output=True, text=True)
    salida = (proceso.stdout + proceso.stderr).strip()
    return proceso.returncode, salida


def hay_cambios_locales() -> str:
    proceso = subprocess.run(
        ["git", "status", "--porcelain"], cwd=RAIZ, capture_output=True, text=True
    )
    return proceso.stdout.strip()


def main() -> int:
    analizador = argparse.ArgumentParser(description="Actualiza esta instalación")
    analizador.add_argument("--aplicar", action="store_true", help="Sin esto solo informa.")
    args = analizador.parse_args()

    print("\n  Actualizando MINAT\n")

    sucios = hay_cambios_locales()
    if sucios:
        print("  Hay cambios sin guardar en esta instalación:\n")
        for linea in sucios.splitlines()[:10]:
            print(f"    {linea}")
        print(
            "\n  No se actualiza así. Un cambio hecho a mano en la máquina de un"
            "\n  cliente es la bifurcación que hay que evitar: si de verdad hace"
            "\n  falta, que sea una función del producto o un campo de"
            "\n  configuración, no una edición local."
        )
        return 1

    pasos = [
        (["git", "pull", "--ff-only"], "Trae la versión nueva"),
        (
            [sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"],
            "Actualiza dependencias",
        ),
        (
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            "Aplica las migraciones pendientes",
        ),
    ]
    for orden, titulo in pasos:
        print(f"  {titulo}...")
        codigo, salida = correr(orden, args.aplicar)
        if codigo != 0:
            print(f"\n  Falló: {' '.join(orden)}\n  {salida[:400]}")
            return 1

    if args.aplicar:
        print("\n  Revisando la instalación:\n")
        subprocess.run([sys.executable, "-m", "scripts.revisar_produccion"], cwd=RAIZ)
        print("\n  Listo. Reinicia el servicio para que tome la versión nueva:")
        print("    Windows : Restart-ScheduledTask -TaskName MINAT")
        print("    Linux   : sudo systemctl restart minat")
    else:
        print("\n  Simulacro. Corre con --aplicar para hacerlo de verdad.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
