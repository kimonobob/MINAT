"""El respaldo completo: una foto de la base, más el espejo de los archivos.

Hasta acá MINAT copiaba al respaldo cada XML y cada CDR apenas se emitían
(`app/tributacion/almacen.py`), pero la base no salía nunca del equipo. Y en
la base vive lo que los archivos no traen: el último número de cada serie,
los negocios, las cuentas, los certificados y sus contraseñas. Con el disco
del local quemado, los XML solos no alcanzan para volver a emitir: MINAT
empezaría la serie en el 1 y repetiría números.

Cómo queda la carpeta de respaldo (MINAT_RESPALDO_RUTA):

    storage/xml/<ruc>/...               el espejo: cada XML, apenas se firma
    storage/cdr/<ruc>/...               cada constancia, apenas llega
    storage/certificates/...            los certificados que usa la base
    base/minat-AAAAMMDD-HHMMSS.db.gz.cifrado    una foto de la base, cifrada
    base/minat-AAAAMMDD-HHMMSS.json             su manifiesto

Restaurar es juntar la foto más nueva con el espejo: ver
`app/core/restauracion.py`.

Tres decisiones:

- **La foto sale de la API de respaldo de SQLite, no de copiar el archivo.**
  En modo WAL lo reciente vive en `minat.db-wal`: copiar solo `minat.db` da
  una base vieja, y copiar los dos con el servicio andando, una que puede no
  abrir. La API lee una instantánea coherente sin frenar a las cajas.
- **El manifiesto se escribe al final.** Una foto sin manifiesto es una que
  se cortó a la mitad, y nadie la usa para restaurar.
- **La llave maestra no viaja, y la foto va cifrada.** La base tiene
  correos, clientes, huellas de contraseñas y la numeración: quien entra a
  la carpeta sincronizada no tiene por qué leerla. Se cifra con una llave
  que sale de la maestra (HKDF, no la maestra misma), así que restaurar
  pide la llave maestra del local, que ya hacía falta para los secretos.
  Sin llave maestra (desarrollo) la foto va sin cifrar y el manifiesto lo
  dice. El espejo de XML y CDR no se cifra: son los comprobantes mismos,
  que el cliente y SUNAT ya tienen, y tienen que poder leerse sin MINAT; los
  certificados del espejo van protegidos por su propia contraseña.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import gzip
import hashlib
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from app.core import turno
from app.core.config import settings
from app.core.registro import obtener
from app.core.secretos import MARCA
from app.tributacion.domain.tiempo import ahora_peru_naive

registro = obtener("respaldo")

FORMATO = 1
FOTOS = "base"
ESPEJO = "storage"

# Cómo va cifrada la foto. Va en el manifiesto: una foto vieja, sin cifrar,
# se sigue pudiendo restaurar.
CIFRADO = "fernet-hkdf-sha256-v1"
EXTENSIONES = (".db.gz.cifrado", ".db.gz")

# Lo que va al espejo. Los PDF no: salen otra vez del XML cuando se piden.
CARPETAS_DEL_ESPEJO = ("xml", "cdr")

# Las fotos que se sacan solas se podan; las que pidió una persona, no.
SE_PODAN = frozenset({"programado", "ensayo"})
TODAS_LAS_DE = timedelta(days=2)
UNA_POR_DIA_DURANTE = 30  # días
UNA_POR_MES_DURANTE = 12  # meses

# Que el servicio termine de arrancar antes de la primera foto.
ESPERA_INICIAL = 120

# Lo que abre la llave maestra. Sin ella, esto no se lee.
COLUMNAS_CIFRADAS = (
    ("negocios", "llave"),
    ("negocios", "certificado_password"),
    ("negocios", "sunat_password"),
    ("usuarios", "totp_secreto"),
)


class ErrorDeRespaldo(Exception):
    """No hay dónde respaldar, o la foto no salió entera."""


@dataclass(frozen=True)
class Foto:
    """Una foto completa: el archivo de la base y su manifiesto."""

    archivo: Path
    manifiesto: dict

    @property
    def nombre(self) -> str:
        return self.manifiesto["nombre"]

    @property
    def creada_en(self) -> datetime:
        return datetime.fromisoformat(self.manifiesto["creado_en"])

    @property
    def motivo(self) -> str:
        return self.manifiesto.get("motivo", "manual")


def raiz() -> Path:
    """La carpeta de respaldo configurada."""
    if not settings.MINAT_RESPALDO_RUTA:
        raise ErrorDeRespaldo(
            "No hay MINAT_RESPALDO_RUTA configurada: no hay adónde respaldar. "
            "Apúntala a una carpeta sincronizada (OneDrive, Drive) o a un disco externo."
        )
    return Path(settings.MINAT_RESPALDO_RUTA).expanduser()


def archivo_de_la_base() -> Path:
    """El archivo SQLite de esta instalación."""
    url = settings.DATABASE_URL
    if not url.startswith("sqlite"):
        raise ErrorDeRespaldo(
            "La foto de la base es para SQLite. Con PostgreSQL se respalda con pg_dump."
        )
    archivo = url.split("///")[-1]
    if not archivo or archivo == ":memory:":
        raise ErrorDeRespaldo("La base vive en memoria: no hay nada que respaldar.")
    return Path(archivo)


def ruta_en_espejo(archivo: Path, carpeta_raiz: Path | None = None) -> Path:
    """Dónde va en el respaldo un archivo del almacén: igual, pero bajo storage/."""
    carpeta_raiz = carpeta_raiz if carpeta_raiz is not None else raiz()
    archivo = Path(archivo)
    try:
        relativa = archivo.relative_to(Path(settings.MINAT_ALMACEN))
    except ValueError:
        # Fuera del almacén solo puede haber un certificado cargado de otra
        # carpeta: va con los demás certificados.
        relativa = Path("certificates", archivo.name)
    return carpeta_raiz / ESPEJO / relativa


def escribir_atomico(destino: Path, contenido: bytes) -> None:
    """Escribe entero o no escribe: un corte a la mitad no deja medio archivo."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    temporal = destino.with_name(destino.name + ".tmp")
    temporal.write_bytes(contenido)
    os.replace(temporal, destino)


def huella(archivo: Path) -> str:
    calculo = hashlib.sha256()
    with archivo.open("rb") as entrada:
        for bloque in iter(lambda: entrada.read(1 << 20), b""):
            calculo.update(bloque)
    return calculo.hexdigest()


# --- la foto de la base ------------------------------------------------------


def llave_de_respaldo(maestra: str | None = None) -> Fernet | None:
    """La llave con que se cifran las fotos, derivada de la maestra.

    Derivada y no la maestra misma: la maestra cifra los secretos de la base
    y no conviene que la misma llave haga dos trabajos. None sin llave
    maestra.
    """
    maestra = (settings.MINAT_LLAVE_MAESTRA if maestra is None else maestra).strip()
    if not maestra:
        return None
    derivada = HKDF(
        algorithm=hashes.SHA256(), length=32, salt=None, info=b"minat-respaldo-v1"
    ).derive(maestra.encode("utf-8"))
    return Fernet(base64.urlsafe_b64encode(derivada))


# Carpetas que un cliente de sincronización saca del equipo solas.
SINCRONIZADAS = ("onedrive", "google drive", "googledrive", "dropbox", "icloud", "box sync")


def sale_del_equipo(carpeta: Path) -> bool:
    """Si el respaldo sobrevive a que se dañe el disco de los datos.

    Lo es una carpeta sincronizada (OneDrive, Drive...), una de red, o una en
    otro disco. Una carpeta cualquiera del mismo disco no: se va con él.
    """
    ruta = carpeta.expanduser().resolve()
    texto = str(ruta).lower()
    if any(marca in texto for marca in SINCRONIZADAS) or texto.startswith("\\\\"):
        return True
    try:
        # El mismo número de dispositivo es el mismo disco (en Windows, el
        # mismo volumen): sirve igual en un servidor Linux con /mnt/respaldo.
        return os.stat(ruta).st_dev != os.stat(Path.cwd()).st_dev
    except OSError:
        return ruta.drive.lower() != Path.cwd().resolve().drive.lower()


# --- quién puede tocar el respaldo -------------------------------------------
#
# El espejo de XML y CDR va sin cifrar a propósito: son los comprobantes, que
# hay obligación de conservar y tienen que poder leerse sin MINAT ni su llave
# (la foto de la base sí va cifrada). Lo que los protege es quién puede
# entrar a la carpeta (reauditoría, REAUD-05). En la PC del desarrollo, la
# carpeta de OneDrive heredaba "Todos puede borrar" y la lectura de un grupo
# creado por otra herramienta.

_SISTEMA = "S-1-5-18"
_ADMINISTRADORES = "S-1-5-32-544"

# Con su ruta completa: un programa que se llame igual y esté antes en el
# PATH no puede hacerse pasar por ellos.
_SYSTEM32 = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"
_WHOAMI = str(_SYSTEM32 / "whoami.exe")
_POWERSHELL = str(_SYSTEM32 / "WindowsPowerShell" / "v1.0" / "powershell.exe")

# Se le pasa la ruta por el entorno, no dentro del texto: así una ruta con
# comillas o espacios no rompe la orden.
_LEER_PERMISOS = (
    "$a = Get-Acl -LiteralPath $env:MINAT_RUTA; "
    "$d = (New-Object System.Security.Principal.NTAccount($a.Owner))"
    ".Translate([System.Security.Principal.SecurityIdentifier]).Value; "
    "Write-Output ('DUENO|' + $d); "
    "foreach ($r in $a.Access) { if ($r.AccessControlType -ne 'Allow') { continue }; "
    "try { $s = $r.IdentityReference.Translate("
    "[System.Security.Principal.SecurityIdentifier]).Value } "
    "catch { $s = $r.IdentityReference.Value }; "
    "Write-Output ($s + '|' + $r.IdentityReference.Value + '|' + $r.FileSystemRights) }"
)


def _sid_propio() -> str | None:
    """El SID de quien corre MINAT, en Windows."""
    salida = subprocess.run(
        [_WHOAMI, "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, timeout=30
    )
    partes = salida.stdout.strip().split(",")
    return partes[-1].strip().strip('"') if salida.returncode == 0 and partes else None


def _permisos_windows(carpeta: Path) -> tuple[str | None, list[tuple[str, str]]]:
    """(SID del dueño, [(SID, nombre)] de quienes tienen algún permiso)."""
    salida = subprocess.run(
        [_POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", _LEER_PERMISOS],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "MINAT_RUTA": str(carpeta)},
    )
    if salida.returncode != 0:
        raise ErrorDeRespaldo(f"No se pudieron leer los permisos de {carpeta}")
    dueno, reglas = None, []
    for linea in salida.stdout.splitlines():
        partes = linea.strip().split("|")
        if partes[0] == "DUENO" and len(partes) > 1:
            dueno = partes[1]
        elif len(partes) >= 2 and partes[0]:
            reglas.append((partes[0], partes[1]))
    return dueno, reglas


def permisos_abiertos(carpeta: Path) -> list[str]:
    """Quiénes más pueden tocar el respaldo, además de los que deben.

    Los que deben: el dueño de la carpeta, quien corre MINAT, el sistema y
    los administradores. Cualquier otro, aunque solo pueda leer o borrar,
    sale en la lista.
    """
    if os.name != "nt":
        return ["otros usuarios del equipo"] if carpeta.stat().st_mode & 0o077 else []
    dueno, reglas = _permisos_windows(carpeta)
    permitidos = {dueno, _sid_propio(), _SISTEMA, _ADMINISTRADORES}
    return sorted({nombre for sid, nombre in reglas if sid not in permitidos})


# Deja de heredar copiando lo heredado, saca los permisos de más (solo los que
# conceden: las reglas que niegan se quedan) y le da control a quien corre
# MINAT y al dueño. Con la API de .NET y no con icacls: icacls no puede quitar
# un SID huérfano (una cuenta que ya no existe), y esos también aparecen.
_CERRAR_PERMISOS = (
    "$c = Get-Item -LiteralPath $env:MINAT_RUTA; "
    "$a = $c.GetAccessControl('Access'); "
    "$a.SetAccessRuleProtection($true, $true); "
    "$c.SetAccessControl($a); "
    "$a = $c.GetAccessControl('Access'); "
    "$quedan = $env:MINAT_PERMITIDOS -split ','; "
    "foreach ($r in @($a.Access)) { if ($r.AccessControlType -ne 'Allow') { continue }; "
    "try { $s = $r.IdentityReference.Translate("
    "[System.Security.Principal.SecurityIdentifier]).Value } "
    "catch { $s = $r.IdentityReference.Value }; "
    "if ($quedan -notcontains $s) { [void]$a.RemoveAccessRuleSpecific($r) } }; "
    "foreach ($s in ($env:MINAT_CONCEDER -split ',')) { if (-not $s) { continue }; "
    "$a.AddAccessRule((New-Object System.Security.AccessControl.FileSystemAccessRule("
    "(New-Object System.Security.Principal.SecurityIdentifier($s)), 'FullControl', "
    "'ContainerInherit,ObjectInherit', 'None', 'Allow'))) }; "
    "$c.SetAccessControl($a)"
)


def cerrar_permisos(carpeta: Path) -> None:
    """Saca a quienes no deben entrar, sin tocar lo demás.

    Se conservan las reglas que niegan (OneDrive le niega a Todos borrar su
    carpeta), y el dueño de la carpeta conserva su acceso aunque MINAT corra
    con otra cuenta: si no, el cliente de OneDrive dejaría de poder
    sincronizarla.
    """
    if os.name != "nt":
        os.chmod(carpeta, 0o700)
        return
    dueno, _ = _permisos_windows(carpeta)
    propio = _sid_propio()
    conceder = [s for s in dict.fromkeys([propio, dueno]) if s]
    salida = subprocess.run(
        [_POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", _CERRAR_PERMISOS],
        capture_output=True,
        text=True,
        timeout=120,
        env={
            **os.environ,
            "MINAT_RUTA": str(carpeta),
            "MINAT_PERMITIDOS": ",".join([*conceder, _SISTEMA, _ADMINISTRADORES]),
            "MINAT_CONCEDER": ",".join(conceder),
        },
    )
    if salida.returncode != 0:
        raise ErrorDeRespaldo(
            f"No se pudieron cerrar los permisos de {carpeta}: {salida.stderr.strip()[:300]}"
        )


def copiar_base(origen: Path, destino: Path) -> dict:
    """Copia coherente de una base SQLite, aunque esté en uso.

    La copia queda en modo DELETE: un solo archivo, sin -wal ni -shm, que se
    abre en cualquier equipo. Devuelve su huella y su tamaño.
    """
    if not Path(origen).is_file():
        raise ErrorDeRespaldo(f"No está la base en {origen}")
    destino.parent.mkdir(parents=True, exist_ok=True)
    fuente = sqlite3.connect(origen, timeout=30)
    try:
        copia = sqlite3.connect(destino)
        try:
            fuente.backup(copia)
            integridad = copia.execute("PRAGMA integrity_check").fetchone()[0]
            copia.execute("PRAGMA journal_mode=DELETE")
        finally:
            copia.close()
    finally:
        fuente.close()
    if integridad != "ok":
        raise ErrorDeRespaldo(f"La copia de la base no pasa integrity_check: {integridad}")
    return {"sha256": huella(destino), "bytes": destino.stat().st_size}


def tomar(
    motivo: str = "manual",
    *,
    si_cambio: bool = False,
    a_fondo: bool = False,
    base: Path | None = None,
    hacia: Path | None = None,
) -> Foto | None:
    """Saca una foto de la base y la deja en <respaldo>/base, con su manifiesto.

    Con `si_cambio` no deja nada si la base es idéntica a la de la última
    foto: la foto de cada hora no llena el respaldo de copias iguales
    mientras el local está cerrado.

    Antes completa el espejo con los XML, CDR y certificados que le falten,
    para que la foto nunca apunte a archivos que el respaldo no tiene. Con
    `a_fondo` compara además el contenido de cada XML (ver
    `completar_espejo`): es lo que hacen la foto a mano y el ensayo, no la
    de cada hora, porque lee todos los archivos.
    """
    carpeta_raiz = hacia if hacia is not None else raiz()
    base = base if base is not None else archivo_de_la_base()
    ahora = ahora_peru_naive()
    with tempfile.TemporaryDirectory(prefix="minat-foto-") as temporal:
        copia = Path(temporal) / "minat.db"
        datos = copiar_base(base, copia)
        anterior = ultima(carpeta_raiz)
        if si_cambio and anterior and anterior.manifiesto["base"]["sha256"] == datos["sha256"]:
            _estado["al_dia"] = ahora
            return None

        contenido = _describir(copia)
        espejo = completar_espejo(
            carpeta_raiz,
            [n["certificado"] for n in contenido["negocios"]],
            huellas=_huellas_registradas(copia) if a_fondo else None,
        )

        carpeta = carpeta_raiz / FOTOS
        carpeta.mkdir(parents=True, exist_ok=True)
        nombre = _nombre_libre(carpeta, ahora)
        llave = llave_de_respaldo() if settings.MINAT_RESPALDO_CIFRADO else None
        comprimido = carpeta / f"{nombre}{EXTENSIONES[0] if llave else EXTENSIONES[1]}"
        _guardar(copia, comprimido, llave)

    manifiesto = {
        "formato": FORMATO,
        "nombre": nombre,
        "creado_en": ahora.isoformat(timespec="seconds"),
        "motivo": motivo,
        "minat_version": settings.APP_VERSION,
        "almacen": _almacen_relativo(),
        "base": {
            "archivo": comprimido.name,
            "sha256": datos["sha256"],
            "bytes": datos["bytes"],
            "sha256_comprimido": huella(comprimido),
            "cifrado": CIFRADO if llave else None,
            "integridad": "ok",
            "revision_alembic": contenido["revision_alembic"],
            "tablas": contenido["tablas"],
        },
        "negocios": [
            {**negocio, "certificado": _ficha_de_certificado(negocio["certificado"])}
            for negocio in contenido["negocios"]
        ],
        "secretos": contenido["secretos"],
        "espejo": espejo,
    }
    escribir_atomico(
        carpeta / f"{nombre}.json",
        json.dumps(manifiesto, ensure_ascii=False, indent=2).encode("utf-8"),
    )
    foto = Foto(archivo=comprimido, manifiesto=manifiesto)
    _estado.update(al_dia=ahora, ultima_foto=foto.manifiesto["creado_en"])
    registro.info("Foto de la base guardada: %s (%s)", nombre, motivo)
    return foto


def _describir(copia: Path) -> dict:
    """Qué hay en la foto, leído de la foto misma: tablas, series y secretos."""
    conexion = sqlite3.connect(copia)
    try:
        tablas = [
            fila[0]
            for fila in conexion.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        conteos = {t: conexion.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tablas}  # nosec B608 - tablas leídas de sqlite_master de la copia
        revision = None
        if "alembic_version" in tablas:
            fila = conexion.execute("SELECT version_num FROM alembic_version").fetchone()
            revision = fila[0] if fila else None

        negocios = []
        if "negocios" in tablas:
            for id_, ruc, certificado in conexion.execute(
                "SELECT id, ruc, certificado_ruta FROM negocios ORDER BY id"
            ):
                series = []
                if "series" in tablas:
                    series = [
                        {"tipo": tipo, "serie": serie, "ultimo_numero": ultimo}
                        for tipo, serie, ultimo in conexion.execute(
                            "SELECT tipo, serie, ultimo_numero FROM series "
                            "WHERE negocio_id = ? ORDER BY tipo, serie",
                            (id_,),
                        )
                    ]
                negocios.append({"ruc": ruc, "certificado": certificado, "series": series})

        secretos = {"cifrados": 0, "en_claro": 0}
        for tabla, columna in COLUMNAS_CIFRADAS:
            if tabla not in tablas:
                continue
            columnas = {fila[1] for fila in conexion.execute(f'PRAGMA table_info("{tabla}")')}
            if columna not in columnas:
                continue
            for (valor,) in conexion.execute(
                f'SELECT "{columna}" FROM "{tabla}" WHERE "{columna}" <> \'\''  # nosec B608 - columnas de COLUMNAS_CIFRADAS
            ):
                clave = "cifrados" if str(valor).startswith(MARCA) else "en_claro"
                secretos[clave] += 1
    finally:
        conexion.close()
    return {
        "tablas": conteos,
        "revision_alembic": revision,
        "negocios": negocios,
        "secretos": secretos,
    }


def _huellas_registradas(copia: Path) -> dict[str, str]:
    """El valor resumen que se registró al emitir cada XML, por su ruta."""
    conexion = sqlite3.connect(copia)
    try:
        filas = conexion.execute(
            "SELECT xml_archivo, hash_firma FROM comprobantes "
            "WHERE xml_archivo IS NOT NULL AND hash_firma IS NOT NULL"
        ).fetchall()
    except sqlite3.OperationalError:
        return {}
    finally:
        conexion.close()
    return {Path(ruta).as_posix(): registrado for ruta, registrado in filas}


def _es_el_registrado(archivo: Path, registrado: str) -> bool:
    """Si este XML es el comprobante que se registró: firma intacta y mismo resumen."""
    from app.tributacion.sunat.firma import ErrorDeFirma, verificar_firma
    from app.tributacion.sunat.representacion import ErrorDeRepresentacion, resumen_de_firma

    crudo = archivo.read_bytes()
    try:
        return verificar_firma(crudo) and resumen_de_firma(crudo) == registrado
    except (ErrorDeFirma, ErrorDeRepresentacion, ValueError, SyntaxError):
        return False


def _ficha_de_certificado(ruta: str | None) -> dict | None:
    if not ruta:
        return None
    archivo = Path(ruta)
    return {
        "ruta": ruta,
        "sha256": huella(archivo) if archivo.is_file() else None,
    }


def _almacen_relativo() -> str:
    """El nombre de la carpeta del almacén, para restaurarlo donde lo busca la base."""
    almacen = Path(settings.MINAT_ALMACEN)
    return almacen.as_posix() if not almacen.is_absolute() else ESPEJO


def _nombre_libre(carpeta: Path, ahora: datetime) -> str:
    nombre = f"minat-{ahora:%Y%m%d-%H%M%S}"
    candidato, vuelta = nombre, 1
    while (carpeta / f"{candidato}.json").exists() or any(
        (carpeta / f"{candidato}{extension}").exists() for extension in EXTENSIONES
    ):
        vuelta += 1
        candidato = f"{nombre}-{vuelta}"
    return candidato


def _guardar(origen: Path, destino: Path, llave: Fernet | None) -> None:
    """Comprime la copia y, si hay llave, la cifra. Se escribe de una vez."""
    datos = gzip.compress(origen.read_bytes(), compresslevel=6)
    escribir_atomico(destino, llave.encrypt(datos) if llave else datos)


def abrir(foto: Foto) -> bytes:
    """Los bytes de la base de una foto: descifrada si hacía falta, descomprimida.

    `ValueError` si está cifrada y no hay llave maestra o es otra.
    """
    from cryptography.fernet import InvalidToken

    contenido = foto.archivo.read_bytes()
    if foto.manifiesto["base"].get("cifrado"):
        llave = llave_de_respaldo()
        if llave is None:
            raise ValueError(
                "la foto está cifrada y esta instalación no tiene MINAT_LLAVE_MAESTRA: "
                "pon la del local en el .env"
            )
        try:
            contenido = llave.decrypt(contenido)
        except InvalidToken as error:
            raise ValueError(
                "la foto está cifrada con otra llave maestra: pon la MINAT_LLAVE_MAESTRA "
                "original del local en el .env"
            ) from error
    return gzip.decompress(contenido)


# --- el espejo de archivos ---------------------------------------------------


def completar_espejo(
    carpeta_raiz: Path,
    certificados: list[str | None] = (),
    *,
    huellas: dict[str, str] | None = None,
) -> dict:
    """Copia al espejo lo que le falte. Nunca pisa lo que ya tiene.

    Un archivo que ya está en el espejo con otro tamaño no se toca: alguno
    de los dos cambió después de escribirse, y cuál es el bueno no lo decide
    el tamaño. Se cuenta y se avisa.

    Con `huellas` (ruta del XML -> valor resumen registrado al emitir) se
    compara el contenido, y ahí sí se puede decidir: si la copia del equipo
    es el comprobante registrado y la del espejo no, la del equipo pasa al
    espejo y la otra queda al lado como `.anterior-<fecha>`. Así se corrigen
    las copias que las pruebas pisaron cuando escribían en el respaldo real.
    """
    almacen = Path(settings.MINAT_ALMACEN)
    locales = [
        archivo
        for cual in CARPETAS_DEL_ESPEJO
        if (almacen / cual).is_dir()
        for archivo in sorted((almacen / cual).rglob("*"))
        if archivo.is_file() and not es_de_trabajo(archivo.name)
    ]
    locales += [Path(c) for c in certificados if c and Path(c).is_file()]

    copiados, distintos, reparados = 0, [], []
    for archivo in locales:
        copia = ruta_en_espejo(archivo, carpeta_raiz)
        relativa = copia.relative_to(carpeta_raiz).as_posix()
        if not copia.exists():
            escribir_atomico(copia, archivo.read_bytes())
            copiados += 1
        elif huellas is None:
            if copia.stat().st_size != archivo.stat().st_size:
                distintos.append(relativa)
        elif copia.read_bytes() != archivo.read_bytes():
            registrado = huellas.get(archivo.as_posix())
            if (
                registrado
                and _es_el_registrado(archivo, registrado)
                and not _es_el_registrado(copia, registrado)
            ):
                marca = f"{ahora_peru_naive():%Y%m%d-%H%M%S}"
                os.replace(copia, copia.with_name(f"{copia.name}.anterior-{marca}"))
                escribir_atomico(copia, archivo.read_bytes())
                reparados.append(relativa)
            else:
                distintos.append(relativa)
    if reparados:
        registro.warning(
            "El respaldo tenía %s XML que no eran los registrados; se repusieron: %s",
            len(reparados),
            ", ".join(reparados[:5]),
        )
    if distintos:
        registro.warning(
            "%s archivo(s) del respaldo no coinciden con los del equipo: %s",
            len(distintos),
            ", ".join(distintos[:5]),
        )
    return {"copiados": copiados, "distintos": distintos, "reparados": reparados}


def es_de_trabajo(nombre: str) -> bool:
    """Lo que no es un comprobante: ocultos, temporales y versiones apartadas."""
    return nombre.startswith(".") or nombre.endswith(".tmp") or ".anterior-" in nombre


# --- fotos guardadas ---------------------------------------------------------


def fotos(carpeta_raiz: Path | None = None) -> list[Foto]:
    """Las fotos completas que hay en el respaldo, de la más nueva a la más vieja."""
    carpeta = (carpeta_raiz if carpeta_raiz is not None else raiz()) / FOTOS
    if not carpeta.is_dir():
        return []
    encontradas = []
    for indice in carpeta.glob("minat-*.json"):
        try:
            manifiesto = json.loads(indice.read_text(encoding="utf-8"))
            archivo = carpeta / manifiesto["base"]["archivo"]
            datetime.fromisoformat(manifiesto["creado_en"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if archivo.is_file():
            encontradas.append(Foto(archivo=archivo, manifiesto=manifiesto))
    return sorted(encontradas, key=lambda f: (f.creada_en, f.nombre), reverse=True)


def ultima(carpeta_raiz: Path | None = None) -> Foto | None:
    todas = fotos(carpeta_raiz)
    return todas[0] if todas else None


def podar(carpeta_raiz: Path | None = None, ahora: datetime | None = None) -> list[str]:
    """Borra las fotos automáticas que sobran, y nunca las pedidas a mano.

    Quedan todas las de los últimos dos días, la última de cada día del
    último mes y la última de cada mes del último año. Y siempre la más
    nueva, aunque sea vieja: un local que estuvo cerrado no se queda sin foto.
    """
    ahora = ahora or ahora_peru_naive()
    podables = [f for f in fotos(carpeta_raiz) if f.motivo in SE_PODAN]
    quedan: set[str] = set()
    dias: set = set()
    meses: set = set()
    for posicion, foto in enumerate(podables):
        cuando = foto.creada_en
        dia, mes = cuando.date(), (cuando.year, cuando.month)
        meses_atras = (ahora.year - cuando.year) * 12 + ahora.month - cuando.month
        queda = (
            posicion == 0
            or ahora - cuando <= TODAS_LAS_DE
            or ((ahora.date() - dia).days <= UNA_POR_DIA_DURANTE and dia not in dias)
            or (meses_atras <= UNA_POR_MES_DURANTE and mes not in meses)
        )
        if queda:
            quedan.add(foto.nombre)
            dias.add(dia)
            meses.add(mes)

    borradas = []
    for foto in podables:
        if foto.nombre in quedan:
            continue
        foto.archivo.unlink(missing_ok=True)
        foto.archivo.with_name(f"{foto.nombre}.json").unlink(missing_ok=True)
        borradas.append(foto.nombre)
    return borradas


# --- solo, cada tanto --------------------------------------------------------
#
# Lo que pasó en la última ronda, para las alertas y el parte del central.
# Vive en memoria: leer la carpeta de respaldo en cada pedido del panel
# sería ir a OneDrive cada vez que alguien mira la pantalla.
_estado: dict = {"al_dia": None, "ultima_foto": None, "error": None, "error_en": None}

# Una ronda a la vez: la del cierre espera a la que quedó andando.
_turno = threading.Lock()


def estado() -> dict:
    """Cómo va el respaldo de la base, sin tocar el disco."""
    return {
        "configurado": bool(settings.MINAT_RESPALDO_RUTA),
        "ultima_foto": _estado["ultima_foto"],
        "al_dia": _estado["al_dia"].isoformat(timespec="seconds") if _estado["al_dia"] else None,
        "error": _estado["error"],
    }


def una_ronda() -> Foto | None:
    """Foto si la base cambió, y poda. Nunca levanta: anota y sigue."""
    try:
        with _turno:
            foto = tomar("programado", si_cambio=True)
            podar()
    except (ErrorDeRespaldo, OSError, sqlite3.Error) as error:
        _estado.update(error=str(error), error_en=ahora_peru_naive())
        registro.warning("No se pudo respaldar la base: %s", error)
        return None
    _estado.update(error=None, error_en=None)
    if _estado["ultima_foto"] is None:
        anterior = ultima()
        _estado["ultima_foto"] = anterior.manifiesto["creado_en"] if anterior else None
    return foto


async def respaldar_cada_tanto() -> None:
    """El bucle. Vive mientras viva el servicio."""
    await asyncio.sleep(ESPERA_INICIAL)
    while True:
        try:
            # Una foto por hora, no una por proceso (app/core/turno.py).
            if turno.es_mio("respaldo"):
                await asyncio.to_thread(una_ronda)
        except Exception:  # pragma: no cover - es la red de seguridad del bucle
            registro.exception("Falló una ronda del respaldo de la base")
        await asyncio.sleep(settings.MINAT_RESPALDO_MINUTOS * 60)


@contextlib.asynccontextmanager
async def respaldando():
    """Arranca el respaldo de la base con el servicio, y saca una última foto al cerrar."""
    if not settings.MINAT_RESPALDO_RUTA:
        registro.warning(
            "Sin MINAT_RESPALDO_RUTA: la base, los XML y las constancias solo viven en este "
            "equipo. Si el disco falla, no hay desde dónde restaurar."
        )
    activo = bool(settings.MINAT_RESPALDO_RUTA) and settings.MINAT_RESPALDO_MINUTOS > 0
    tarea = asyncio.create_task(respaldar_cada_tanto()) if activo else None
    try:
        yield
    finally:
        if tarea is not None:
            tarea.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await tarea
            # Lo del último rato antes de cerrar, que la ronda de la hora
            # todavía no levantó. Con tope: cerrar no puede colgarse por un
            # disco de red que no contesta.
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(asyncio.to_thread(una_ronda), timeout=30)


__all__ = [
    "COLUMNAS_CIFRADAS",
    "ESPEJO",
    "FOTOS",
    "ErrorDeRespaldo",
    "Foto",
    "archivo_de_la_base",
    "completar_espejo",
    "copiar_base",
    "es_de_trabajo",
    "escribir_atomico",
    "estado",
    "fotos",
    "huella",
    "podar",
    "raiz",
    "respaldando",
    "ruta_en_espejo",
    "tomar",
    "ultima",
    "una_ronda",
]
