"""Revisa dependencias, código y cobertura, y deja un informe con fecha.

    python -m scripts.auditar            # todo, corriendo la suite con cobertura
    python -m scripts.auditar --rapido   # sin correr la suite

El informe queda en docs/analisis/analisis-AAAA-MM-DD.md y no lleva secretos:
nombres de paquetes, avisos, conteos y porcentajes.

Falla (código 1) si hay un aviso de seguridad en un paquete que corre en el
servidor o en el .exe, un hallazgo medio o alto de bandit sin justificar, o
pruebas que no pasan. Los avisos de paquetes que solo usa el desarrollo se
informan sin fallar: no viajan a ningún local.

Antes esto se corría a mano, con herramientas instaladas en otro lado, y la
reauditoría no las encontró (REAUD-08).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import date
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from scripts.congelar_dependencias import _cierre, _raices

RAIZ = Path(__file__).resolve().parent.parent
CARPETA = RAIZ / "docs" / "analisis"
CODIGO = ["app", "scripts", "despliegue", "run.py"]

# Lo que el .exe lleva además de requirements.txt: la ventana. Está en
# requirements-dev.txt porque el servidor no la usa, pero viaja a cada local.
DEL_EXE = ["pywebview"]


def _correr(orden: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(orden, cwd=RAIZ, capture_output=True, text=True, encoding="utf-8")


def paquetes_de_produccion() -> set[str]:
    """Los que corren en el servidor o en el .exe, y todo lo que arrastran."""
    raices = _raices(RAIZ / "requirements.txt") + [Requirement(p) for p in DEL_EXE]
    return set(_cierre(raices))


def dependencias() -> dict:
    """pip-audit sobre el lock, separando producción de desarrollo."""
    salida = _correr(
        [
            sys.executable,
            "-m",
            "pip_audit",
            "-r",
            "requirements-lock.txt",
            "-f",
            "json",
            "--progress-spinner",
            "off",
        ]
    )
    try:
        datos = json.loads(salida.stdout)
    except json.JSONDecodeError:
        return {"error": (salida.stderr or salida.stdout).strip()[:500]}
    produccion = paquetes_de_produccion()
    con_avisos = []
    for paquete in datos.get("dependencies", []):
        avisos = paquete.get("vulns") or []
        if not avisos:
            continue
        nombre = canonicalize_name(paquete["name"])
        arreglos = sorted({v for a in avisos for v in a.get("fix_versions", [])})
        con_avisos.append(
            {
                "paquete": nombre,
                "version": paquete["version"],
                "avisos": len(avisos),
                "arreglado_en": arreglos[-1] if arreglos else None,
                "produccion": nombre in produccion,
            }
        )
    return {"revisados": len(datos.get("dependencies", [])), "con_avisos": con_avisos}


def codigo() -> dict:
    """bandit sobre el código: cuántos hallazgos por severidad."""
    salida = _correr([sys.executable, "-m", "bandit", "-r", *CODIGO, "-f", "json", "-q"])
    try:
        datos = json.loads(salida.stdout)
    except json.JSONDecodeError:
        return {"error": (salida.stderr or salida.stdout).strip()[:500]}
    totales = datos["metrics"]["_totals"]
    medios_y_altos = [
        f"{r['filename'].replace(chr(92), '/')}:{r['line_number']} {r['test_id']}"
        for r in datos["results"]
        if r["issue_severity"] in ("MEDIUM", "HIGH")
    ]
    return {
        "altos": totales.get("SEVERITY.HIGH", 0),
        "medios": totales.get("SEVERITY.MEDIUM", 0),
        "bajos": totales.get("SEVERITY.LOW", 0),
        # bandit cuenta los `# nosec` como pruebas salteadas.
        "justificados": totales.get("skipped_tests", 0) or totales.get("nosec", 0),
        "lineas": totales.get("loc", 0),
        "medios_y_altos": medios_y_altos,
    }


# La última línea de pytest, entera: "1 failed, 984 passed, 1 skipped in 245.84s".
# Antes se leía desde "passed" y la falla, que va delante, no llegaba al informe.
_RESUMEN = re.compile(r"^=*\s*((?:\d+ \w+, )*\d+ \w+ in [\d.]+s\b[^=\n]*?)\s*=*$", re.MULTILINE)
# "FAILED tests/x.py::prueba - mensaje": solo el nombre; el mensaje puede traer datos.
_FALLIDA = re.compile(r"^(?:FAILED|ERROR) (\S+)", re.MULTILINE)


def leer_pytest(texto: str) -> dict:
    """Lo que dice la salida de pytest, sin perder las fallas."""
    total = re.search(r"^TOTAL\s+\d+\s+\d+\s+(\d+)%", texto, re.MULTILINE)
    resumenes = _RESUMEN.findall(texto)
    return {
        "porcentaje": int(total.group(1)) if total else None,
        "resumen": resumenes[-1] if resumenes else None,
        "fallidas": _FALLIDA.findall(texto),
    }


def cobertura() -> dict:
    """La suite con cobertura de `app/`."""
    salida = _correr(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov=app",
            "--cov-report=term",
            "-W",
            "ignore",
            "-p",
            "no:cacheprovider",
        ]
    )
    return {
        **leer_pytest(salida.stdout),
        "codigo": salida.returncode,
        "fallo": salida.returncode != 0,
    }


def _version(paquete: str) -> str:
    try:
        return metadata.version(paquete)
    except metadata.PackageNotFoundError:
        return "?"


def informe(deps: dict, cod: dict, cob: dict | None) -> str:
    hoy = date.today().isoformat()
    lineas = [
        f"# Análisis de MINAT, {hoy}",
        "",
        f"Generado con `python -m scripts.auditar` (pip-audit {_version('pip-audit')}, "
        f"bandit {_version('bandit')}, coverage {_version('coverage')}). Sin secretos: "
        "solo paquetes, conteos y porcentajes.",
        "",
        "## Dependencias (pip-audit sobre `requirements-lock.txt`)",
        "",
    ]
    if "error" in deps:
        lineas.append(f"No se pudo correr: {deps['error']}")
    else:
        lineas.append(f"Paquetes revisados: {deps['revisados']}.")
        lineas.append("")
        if deps["con_avisos"]:
            lineas += [
                "| Paquete | Versión | Avisos | Corregido en | Dónde corre |",
                "|---|---|---:|---|---|",
            ]
            for p in deps["con_avisos"]:
                donde = "servidor o .exe" if p["produccion"] else "solo desarrollo"
                lineas.append(
                    f"| {p['paquete']} | {p['version']} | {p['avisos']} | "
                    f"{p['arreglado_en'] or '-'} | {donde} |"
                )
        else:
            lineas.append("Ningún aviso.")
    lineas += ["", "## Código (bandit)", ""]
    if "error" in cod:
        lineas.append(f"No se pudo correr: {cod['error']}")
    else:
        lineas.append(
            f"Sobre `{'`, `'.join(CODIGO)}` ({cod['lineas']} líneas): {cod['altos']} altos, "
            f"{cod['medios']} medios, {cod['bajos']} bajos; {cod['justificados']} "
            "justificados en el código con `# nosec` y su motivo."
        )
        for hallazgo in cod["medios_y_altos"]:
            lineas.append(f"- {hallazgo}")
    lineas += ["", "## Pruebas y cobertura", ""]
    if cob is None:
        lineas.append("No se corrió la suite (`--rapido`).")
    else:
        lineas.append(f"Suite: {cob['resumen'] or 'sin resumen'}.")
        if cob["fallidas"]:
            lineas.append(f"Fallaron: {', '.join(f'`{f}`' for f in cob['fallidas'])}.")
        elif cob["fallo"]:
            lineas.append(f"pytest terminó con código {cob['codigo']} sin nombrar una prueba.")
        lineas.append(
            f"Cobertura de `app/`: {cob['porcentaje']}%."
            if cob["porcentaje"] is not None
            else "Cobertura: no se pudo leer."
        )
    lineas += [
        "",
        "## Lo que esto no es",
        "",
        "No es una prueba de penetración ni una certificación: es lo que las herramientas "
        "encuentran en el código y en las versiones fijadas.",
        "",
    ]
    return "\n".join(lineas)


def main(argumentos: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(description="Análisis de dependencias, código y cobertura")
    lector.add_argument("--rapido", action="store_true", help="sin correr la suite")
    args = lector.parse_args(argumentos)

    deps = dependencias()
    cod = codigo()
    cob = None if args.rapido else cobertura()

    CARPETA.mkdir(parents=True, exist_ok=True)
    destino = CARPETA / f"analisis-{date.today().isoformat()}.md"
    destino.write_text(informe(deps, cod, cob), encoding="utf-8")
    print(f"Informe: {destino.relative_to(RAIZ)}")

    problemas = []
    if "error" in deps or any(p["produccion"] for p in deps.get("con_avisos", [])):
        problemas.append("avisos de seguridad en paquetes de producción (o pip-audit no corrió)")
    if "error" in cod or cod.get("altos") or cod.get("medios"):
        problemas.append("hallazgos medios o altos de bandit (o bandit no corrió)")
    if cob is not None and (cob["fallo"] or cob["porcentaje"] is None):
        problemas.append("pruebas que no pasan")
    for problema in problemas:
        print(f"  FALLA: {problema}")
    if not problemas:
        print("  Sin avisos en producción, sin hallazgos medios ni altos.")
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(main())
