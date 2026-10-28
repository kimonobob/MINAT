"""Ensayo de restauración: comprobar que el respaldo de verdad sirve.

    python -m scripts.ensayo_restauracion
    python -m scripts.ensayo_restauracion --sin-foto-nueva   # usa la última que ya hay
    python -m scripts.ensayo_restauracion --conservar        # no borra lo restaurado

Un respaldo que nunca se restauró es una esperanza, no un respaldo. Esto
hace lo mismo que alguien el día que se quema el disco, sin tocar la
instalación de verdad:

1. Saca una foto de la base hacia MINAT_RESPALDO_RUTA (o usa la última).
2. La restaura, junto con el espejo de archivos, en una carpeta limpia
   fuera de la instalación, como si fuera otra PC.
3. Arranca MINAT ahí, en un proceso aparte que solo ve esa carpeta, con
   SUNAT simulado y sin reintento, central, respaldo ni actualizador: no
   puede mandar nada a ningún lado. Prueba que la llave de cada caja entre
   y calcule una venta, sin emitir ni gastar numeración.
4. Compara lo restaurado con la foto (cada tabla, cada serie, cada archivo)
   y con la instalación original (los mismos hallazgos, ni uno más).
5. Deja la evidencia en data/archivo/ensayos/, sin secretos, y borra la
   carpeta restaurada, que es una copia de datos tributarios.

Sale con 0 si la restauración es fiel y no hay nada pendiente, 1 si es fiel
pero arrastra hallazgos que ya tenía la original, y 2 si perdió algo o no
arrancó.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from sqlalchemy import select

from app.core import respaldo
from app.core.config import settings
from app.core.database import SesionLocal, crear_tablas
from app.core.restauracion import ErrorDeRestauracion, restaurar, revisar_instalacion
from app.core.secretos import ErrorDeSecreto
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import ahora_peru_naive
from app.tributacion.integridad import comprobante_del_archivo

PROYECTO = Path(__file__).resolve().parent.parent
EVIDENCIA = Path("data/archivo/ensayos")

# El MINAT restaurado corre con todo lo que sale hacia afuera apagado.
AISLADO = {
    "DATABASE_URL": "sqlite:///./data/minat.db",
    "SUNAT_ENV": "simulado",
    "SUNAT_ALLOW_PRODUCTION": "false",
    "MINAT_RESPALDO_RUTA": "",
    "MINAT_RESPALDO_MINUTOS": "0",
    "MINAT_REINTENTO_MINUTOS": "0",
    "MINAT_CENTRAL_URL": "",
    "MINAT_REPO_ACTUALIZACIONES": "",
    "MINAT_ACTUALIZACION_URL": "",
    "MINAT_POS_RUTA": "",
    "MINAT_EXIGIR_LICENCIA": "false",
}

# Una venta para calcular, no para emitir: no gasta número ni escribe nada.
VENTA_DE_PRUEBA = {
    "tipo": "03",
    "serie": "B001",
    "moneda": "PEN",
    "cliente": {
        "tipo_documento": "1",
        "numero_documento": "12345678",
        "nombre_razon_social": "Ensayo de restauracion",
    },
    "items": [
        {
            "codigo": "ENSAYO",
            "descripcion": "Prueba de restauracion",
            "unidad_medida": "NIU",
            "cantidad": "1",
            "precio_unitario": "1.18",
            "afectacion_igv": "10",
        }
    ],
}


def main(argumentos: list[str] | None = None) -> int:
    partes = argparse.ArgumentParser(description="Ensaya restaurar MINAT desde su respaldo")
    partes.add_argument("--sin-foto-nueva", action="store_true", help="Usar la última foto que hay")
    partes.add_argument("--conservar", action="store_true", help="No borrar la carpeta restaurada")
    partes.add_argument("--revisar-aqui", metavar="SALIDA", help=argparse.SUPPRESS)
    opciones = partes.parse_args(argumentos)

    if opciones.revisar_aqui:
        return revisar_aqui(Path(opciones.revisar_aqui))
    return ensayar(foto_nueva=not opciones.sin_foto_nueva, conservar=opciones.conservar)


# --- el ensayo, desde la instalación original ------------------------------


def ensayar(*, foto_nueva: bool = True, conservar: bool = False) -> int:
    marca = ahora_peru_naive()
    try:
        carpeta_respaldo = respaldo.raiz()
        crear_tablas()
        origen = _revisar_origen()
        foto = respaldo.tomar("ensayo", a_fondo=True) if foto_nueva else respaldo.ultima()
        if foto is None:
            print(f"No hay fotos en {carpeta_respaldo / respaldo.FOTOS}: quita --sin-foto-nueva.")
            return 2
    except respaldo.ErrorDeRespaldo as error:
        print(f"No se puede ensayar: {error}")
        return 2

    carpeta = Path(tempfile.mkdtemp(prefix="minat-ensayo-"))
    try:
        try:
            informe = restaurar(carpeta_respaldo, carpeta, foto=foto.nombre)
        except ErrorDeRestauracion as error:
            print(f"La restauración falló: {error}")
            return 2
        arrancada = _arrancar_restaurada(carpeta, foto)
        comparacion = comparar(origen, foto, informe, arrancada, carpeta)
    finally:
        if conservar:
            print(f"Lo restaurado quedó en {carpeta}")
        else:
            shutil.rmtree(carpeta, ignore_errors=True)

    evidencia = {
        "cuando": marca.isoformat(timespec="seconds"),
        "minat_version": settings.APP_VERSION,
        "respaldo": str(carpeta_respaldo),
        "foto": informe.foto,
        "espejo": foto.manifiesto.get("espejo"),
        "carpeta_restaurada": str(carpeta),
        "carpeta_conservada": conservar,
        "correlativos_adelantados": informe.correlativos_adelantados,
        "arranque": arrancada.get("arranque"),
        "llaves": arrancada.get("llaves"),
        "comparacion": comparacion,
        "origen": _resumen(origen),
        "restaurada": _resumen(arrancada.get("revision")),
    }
    destino = EVIDENCIA / f"restauracion-{marca:%Y%m%d-%H%M%S}.json"
    respaldo.escribir_atomico(
        destino, json.dumps(evidencia, ensure_ascii=False, indent=2).encode("utf-8")
    )
    imprimir(evidencia, destino)
    if not comparacion["fiel"]:
        return 2
    return 0 if comparacion["limpia"] else 1


def _revisar_origen() -> dict:
    sesion = SesionLocal()
    try:
        return revisar_instalacion(sesion, Path.cwd()).como_dict()
    finally:
        sesion.close()


def _arrancar_restaurada(carpeta: Path, foto: respaldo.Foto) -> dict:
    """Arranca MINAT sobre lo restaurado, en otro proceso, y trae lo que vio."""
    salida = carpeta / "ensayo-arranque.json"
    entorno = {
        clave: valor
        for clave, valor in os.environ.items()
        if not clave.startswith(("MINAT_", "SUNAT_", "CERTIFICATE_"))
    }
    entorno.update(AISLADO)
    entorno["MINAT_ALMACEN"] = foto.manifiesto.get("almacen") or respaldo.ESPEJO
    for ajuste in type(settings).model_fields:
        if ajuste.endswith(("_API_URL", "_API_TOKEN")):
            entorno[ajuste] = ""
    # La misma llave maestra: es la que tendría que estar en la PC nueva.
    entorno["MINAT_LLAVE_MAESTRA"] = settings.MINAT_LLAVE_MAESTRA
    entorno["PYTHONPATH"] = os.pathsep.join(
        p for p in (str(PROYECTO), os.environ.get("PYTHONPATH", "")) if p
    )
    proceso = subprocess.run(
        [sys.executable, "-m", "scripts.ensayo_restauracion", "--revisar-aqui", str(salida)],
        cwd=carpeta,
        env=entorno,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    if proceso.returncode != 0 or not salida.is_file():
        cola = (proceso.stderr or proceso.stdout or "").strip().splitlines()[-15:]
        return {"error": "\n".join(cola) or f"salió con {proceso.returncode}"}
    return json.loads(salida.read_text(encoding="utf-8"))


def comparar(origen: dict, foto, informe, arrancada: dict, carpeta: Path) -> dict:
    """Lo restaurado contra la foto y contra la original. Devuelve el veredicto."""
    fallas: list[str] = []
    if "error" in arrancada:
        fallas.append(f"MINAT no arrancó sobre lo restaurado: {arrancada['error']}")
        return {"fiel": False, "limpia": False, "fallas": fallas}

    arranque = arrancada["arranque"]
    if arranque["raiz"] != 200 or arranque["salud"] != 200:
        fallas.append(f"El arranque respondió {arranque['raiz']} / {arranque['salud']}")
    if arranque["version"] != settings.APP_VERSION:
        fallas.append(f"Arrancó la versión {arranque['version']}, no {settings.APP_VERSION}")
    for llave in arrancada["llaves"]:
        if not llave["ok"]:
            fallas.append(f"La caja de {llave['ruc']} no entra: {llave['estado']}")

    restaurada = arrancada["revision"]
    creadas = sum(1 for a in informe.correlativos_adelantados if a["antes"] == 0)
    esperadas = dict(foto.manifiesto["base"]["tablas"])
    if "series" in esperadas:
        esperadas["series"] += creadas
    for tabla, filas in esperadas.items():
        if restaurada["conteos"].get(tabla) != filas:
            fallas.append(
                f"La tabla {tabla} tenía {filas} fila(s) y volvió con "
                f"{restaurada['conteos'].get(tabla)}"
            )

    vamos_en = {(s["ruc"], s["tipo"], s["serie"]): s["ultimo_numero"] for s in restaurada["series"]}
    for negocio in foto.manifiesto["negocios"]:
        for serie in negocio["series"]:
            clave = (negocio["ruc"], serie["tipo"], serie["serie"])
            if vamos_en.get(clave, -1) < serie["ultimo_numero"]:
                fallas.append(f"La serie {clave} volvió atrás")
    atrasadas = [s for s in restaurada["series"] if not s["siguiente_libre"]]
    for serie in atrasadas:
        fallas.append(f"El próximo número de {serie['serie']} de {serie['ruc']} ya existe")

    archivos = _comparar_archivos(Path.cwd(), carpeta, foto)
    fallas += [f"No volvió: {a}" for a in archivos["faltan"]]

    # Un XML que volvió distinto se juzga con la firma y lo registrado:
    # - la original tiene un hallazgo con ese comprobante y la restaurada no:
    #   el espejo guarda el que se firmó, y restaurar lo repara;
    # - las dos tienen hallazgo: el original no está en ningún lado, y
    #   restaurar no lo empeora;
    # - la original está bien y la restaurada no: el respaldo guarda una
    #   copia mala, y eso sí es una falla.
    # Una constancia distinta se perdona solo si su comprobante está dañado en
    # los dos lados: es el mismo daño.
    con_hallazgo_antes = {(h["ruc"], h["comprobante"]) for h in origen["hallazgos"]}
    con_hallazgo_ahora = {(h["ruc"], h["comprobante"]) for h in restaurada["hallazgos"]}
    reparados, danados_en_los_dos = [], []
    for relativa in archivos["distintos"]:
        partes = _comprobante_de(relativa)
        clave = (partes[0], f"{partes[2]}-{partes[3]:08d}") if partes else None
        if clave in con_hallazgo_antes and relativa.startswith("xml/"):
            destino = danados_en_los_dos if clave in con_hallazgo_ahora else reparados
            destino.append(relativa)
        elif clave in con_hallazgo_antes and clave in con_hallazgo_ahora:
            danados_en_los_dos.append(relativa)
        else:
            fallas.append(f"Volvió distinto: {relativa}")

    if restaurada["secretos"]["abren"] != origen["secretos"]["abren"]:
        fallas.append(
            f"Abren {restaurada['secretos']['abren']} secreto(s); en la original, "
            f"{origen['secretos']['abren']}"
        )
    estados = {c["ruc"]: c["estado"] for c in origen["certificados"]}
    for certificado in restaurada["certificados"]:
        if certificado["estado"] != estados.get(certificado["ruc"]):
            fallas.append(f"El certificado de {certificado['ruc']}: {certificado['estado']}")

    # Lo que el respaldo trae de más (XML que el equipo ya no tiene: de antes
    # de un reinicio, o emitidos después de la foto) vuelve como "sin
    # registro". No es una pérdida, pero alguien tiene que mirarlo.
    de_mas = {
        (p[0], f"{p[1]}-{p[2]}-{p[3]:08d}")
        for r in archivos["solo_en_el_respaldo"]
        if (p := _comprobante_de(r))
    }
    rucs_de_mas = {r.split("/")[1] for r in archivos["solo_en_el_respaldo"] if r.startswith("xml/")}
    de_antes = {_clave(h) for h in origen["hallazgos"]}
    ya_estaban, traidos_del_respaldo = [], []
    for hallazgo in restaurada["hallazgos"]:
        if _clave(hallazgo) in de_antes:
            ya_estaban.append(hallazgo)
        elif (hallazgo["tipo"] == "xml_sin_registro" and _comprobante(hallazgo) in de_mas) or (
            hallazgo["tipo"] == "negocio_sin_registro" and hallazgo["ruc"] in rucs_de_mas
        ):
            traidos_del_respaldo.append(hallazgo)
        else:
            fallas.append(
                f"Hallazgo nuevo: {hallazgo['tipo']} {hallazgo['ruc']} {hallazgo['comprobante']}"
            )

    return {
        "fiel": not fallas,
        "limpia": not fallas and not restaurada["hallazgos"] and not restaurada["problemas"],
        "fallas": fallas,
        "problemas_que_ya_estaban": [
            p for p in restaurada["problemas_de_firma"] if p in origen["problemas_de_firma"]
        ],
        "archivos": archivos["cuentas"],
        "reparados_por_el_respaldo": reparados,
        "danados_en_el_equipo_y_en_el_respaldo": danados_en_los_dos,
        "solo_en_el_respaldo": archivos["solo_en_el_respaldo"],
        "hallazgos_que_ya_estaban": [_clave(h) for h in ya_estaban],
        "hallazgos_traidos_del_respaldo": [_clave(h) for h in traidos_del_respaldo],
        "hallazgos_resueltos_al_restaurar": sorted(
            de_antes - {_clave(h) for h in restaurada["hallazgos"]}
        ),
    }


def _clave(hallazgo: dict) -> str:
    return f"{hallazgo['tipo']}|{hallazgo['ruc']}|{hallazgo['comprobante']}"


def _comprobante(hallazgo: dict) -> tuple[str, str]:
    return hallazgo["ruc"], hallazgo["comprobante"]


def _comprobante_de(relativa: str) -> tuple[str, str, str, int] | None:
    """(RUC, tipo, serie, número) de un XML o de su constancia (R-<nombre>.zip)."""
    nombre = Path(relativa).name
    if nombre.startswith("R-") and nombre.endswith(".zip"):
        nombre = f"{nombre[2:-4]}.xml"
    return comprobante_del_archivo(nombre)


def _comparar_archivos(origen: Path, restaurada: Path, foto) -> dict:
    """Cada XML, constancia y certificado de la original, byte a byte en la restaurada."""
    almacen = Path(settings.MINAT_ALMACEN)
    destino = restaurada / (foto.manifiesto.get("almacen") or respaldo.ESPEJO)
    faltan, distintos, cuentas = [], [], {}
    for cual in respaldo.CARPETAS_DEL_ESPEJO:
        base = origen / almacen / cual
        locales = (
            [a for a in base.rglob("*") if a.is_file() and not respaldo.es_de_trabajo(a.name)]
            if base.is_dir()
            else []
        )
        cuentas[cual] = len(locales)
        for archivo in locales:
            relativa = archivo.relative_to(base)
            copia = destino / cual / relativa
            if not copia.is_file():
                faltan.append(f"{cual}/{relativa.as_posix()}")
            elif respaldo.huella(copia) != respaldo.huella(archivo):
                distintos.append(f"{cual}/{relativa.as_posix()}")
    for negocio in foto.manifiesto["negocios"]:
        ficha = negocio.get("certificado")
        if not ficha or not ficha.get("sha256"):
            continue
        copia = restaurada / ficha["ruta"]
        if not copia.is_file():
            faltan.append(ficha["ruta"])
        elif respaldo.huella(copia) != ficha["sha256"]:
            distintos.append(ficha["ruta"])
    cuentas["certificados"] = sum(1 for n in foto.manifiesto["negocios"] if n.get("certificado"))

    en_destino = {
        f"{cual}/{a.relative_to(destino / cual).as_posix()}"
        for cual in respaldo.CARPETAS_DEL_ESPEJO
        if (destino / cual).is_dir()
        for a in (destino / cual).rglob("*")
        if a.is_file()
    }
    en_origen = {
        f"{cual}/{a.relative_to(origen / almacen / cual).as_posix()}"
        for cual in respaldo.CARPETAS_DEL_ESPEJO
        if (origen / almacen / cual).is_dir()
        for a in (origen / almacen / cual).rglob("*")
        if a.is_file() and not respaldo.es_de_trabajo(a.name)
    }
    return {
        "faltan": faltan,
        "distintos": distintos,
        "cuentas": cuentas,
        "solo_en_el_respaldo": sorted(en_destino - en_origen),
    }


def _resumen(revision: dict | None) -> dict | None:
    """Lo que entra a la evidencia: cuentas y hallazgos, nunca un secreto."""
    if not revision:
        return None
    return {
        "comprobantes": revision["conteos"].get("comprobantes"),
        "negocios": revision["conteos"].get("negocios"),
        "usuarios": revision["conteos"].get("usuarios"),
        "series": revision["series"],
        "secretos": {
            "cifrados": revision["secretos"]["cifrados"],
            "abren": revision["secretos"]["abren"],
            "no_abren": len(revision["secretos"]["no_abren"]),
            "en_claro": revision["secretos"]["en_claro"],
        },
        "certificados": revision["certificados"],
        "hallazgos": [
            {k: h[k] for k in ("tipo", "severidad", "ruc", "comprobante")}
            for h in revision["hallazgos"]
        ],
    }


def imprimir(evidencia: dict, destino: Path) -> None:
    comparacion = evidencia["comparacion"]
    foto = evidencia["foto"]
    print(f"Foto: {foto['nombre']} ({foto['motivo']}), de {evidencia['respaldo']}")
    print(f"Restaurada en una carpeta limpia: {evidencia['carpeta_restaurada']}")
    arranque = evidencia.get("arranque")
    if arranque:
        print(
            f"  MINAT {arranque['version']} arrancó ahí: / {arranque['raiz']}, "
            f"salud {arranque['salud']}"
        )
    for llave in evidencia.get("llaves") or []:
        print(f"  caja de {llave['ruc']}: {llave['estado']}")
    restaurada = evidencia.get("restaurada")
    if restaurada:
        secretos = restaurada["secretos"]
        print(f"  comprobantes: {restaurada['comprobantes']}, negocios: {restaurada['negocios']}")
        print(f"  secretos que abren: {secretos['abren']} de {secretos['cifrados']}")
        for certificado in restaurada["certificados"]:
            print(f"  certificado de {certificado['ruc']}: {certificado['estado']}")
    cuentas = comparacion.get("archivos", {})
    if cuentas:
        print(
            f"  archivos comparados byte a byte: {cuentas.get('xml', 0)} XML, "
            f"{cuentas.get('cdr', 0)} constancias, {cuentas.get('certificados', 0)} certificado(s)"
        )
    for reparado in (evidencia.get("espejo") or {}).get("reparados", []):
        print(f"  repuesto en el respaldo con el registrado (el otro quedó al lado): {reparado}")
    for ajuste in evidencia["correlativos_adelantados"]:
        print(
            f"  serie {ajuste['serie']} (tipo {ajuste['tipo']}) adelantada "
            f"de {ajuste['antes']} a {ajuste['ahora']}"
        )
    etiquetas = (
        ("reparados_por_el_respaldo", "el respaldo trae la versión buena; la del equipo no"),
        ("danados_en_el_equipo_y_en_el_respaldo", "dañado en el equipo y en el respaldo"),
        ("solo_en_el_respaldo", "solo está en el respaldo"),
        ("hallazgos_que_ya_estaban", "ya estaba en la original"),
        ("problemas_que_ya_estaban", "ya estaba en la original"),
        ("hallazgos_traidos_del_respaldo", "lo trajo el respaldo"),
        ("hallazgos_resueltos_al_restaurar", "resuelto al restaurar"),
    )
    for clave, etiqueta in etiquetas:
        for cosa in comparacion.get(clave, []):
            print(f"  [{etiqueta}] {cosa.replace('|', ' ')}")
    for falla in comparacion["fallas"]:
        print(f"  [FALLA] {falla}")

    if not comparacion["fiel"]:
        veredicto = "La restauración NO es fiel: revisa las fallas."
    elif comparacion["limpia"]:
        veredicto = "Restauración fiel y sin hallazgos: el respaldo sirve."
    else:
        veredicto = (
            "Restauración fiel: no se perdió nada. Lo pendiente ya estaba en la instalación "
            "original o es de más en el respaldo."
        )
    print(f"\n{veredicto}\nEvidencia: {destino}")


# --- dentro del MINAT restaurado -------------------------------------------


def revisar_aqui(salida: Path) -> int:
    """Corre en el proceso aparte, con la carpeta restaurada como carpeta actual."""
    from fastapi.testclient import TestClient

    from app.main import app

    # Como la ventana de la misma PC (127.0.0.1): fuera de desarrollo, MINAT
    # rechaza HTTP que venga de otro equipo, y el ensayo prueba el arranque,
    # no la red.
    cliente = TestClient(app, client=("127.0.0.1", 50000))
    raiz = cliente.get("/")
    salud = cliente.get("/api/v1/health")
    sesion = SesionLocal()
    try:
        revision = revisar_instalacion(sesion, Path.cwd()).como_dict()
        llaves = _probar_llaves(sesion, cliente)
    finally:
        sesion.close()
    resultado = {
        "arranque": {
            "raiz": raiz.status_code,
            "version": raiz.json().get("version") if raiz.status_code == 200 else None,
            "salud": salud.status_code,
        },
        "llaves": llaves,
        "revision": revision,
    }
    salida.write_text(json.dumps(resultado, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def _probar_llaves(sesion, cliente) -> list[dict]:
    """Cada caja entra con su llave de siempre y calcula una venta, sin emitir."""
    resultados = []
    for negocio in sesion.scalars(select(Negocio).order_by(Negocio.id)):
        ficha = {"ruc": negocio.ruc, "activo": negocio.activo}
        if not negocio.llave_cifrada:
            resultados.append({**ficha, "estado": "no tiene llave guardada", "ok": True})
            continue
        try:
            llave = negocio.llave
        except ErrorDeSecreto:
            estado = "su llave no abre con la llave maestra"
            resultados.append({**ficha, "estado": estado, "ok": False})
            continue
        respuesta = cliente.post(
            "/api/v1/tributacion/calcular",
            json=VENTA_DE_PRUEBA,
            headers={"Authorization": f"Bearer {llave}"},
        )
        del llave
        if respuesta.status_code == 200:
            estado, ok = "entra con su llave y calcula una venta", True
        elif not negocio.activo and respuesta.status_code == 401:
            estado, ok = "desactivado: no entra, como corresponde", True
        else:
            estado, ok = f"no entra: HTTP {respuesta.status_code}", False
        resultados.append({**ficha, "estado": estado, "ok": ok})
    return resultados


if __name__ == "__main__":
    sys.exit(main())
