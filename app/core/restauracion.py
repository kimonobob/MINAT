"""Volver a poner en pie una instalación a partir de su respaldo.

    python -m scripts.restaurar --desde <MINAT-respaldo> --hacia <MINAT-datos>

Junta la foto más nueva de la base con el espejo de archivos, y revisa que
lo restaurado sirva para seguir emitiendo, no solo que esté:

1. La foto coincide con su manifiesto y pasa integrity_check.
2. Nunca escribe encima de una instalación con datos: lo que haya se aparta
   a `antes-de-restaurar-<fecha>/`, y solo si se pidió.
3. **La numeración sigue donde iba.** La foto puede ser de hace una hora y
   el espejo tener los XML de esa hora. Una serie que quedó atrás se
   adelanta hasta el último número que hay en el disco: repetir un número es
   lo único que SUNAT no perdona; un hueco, sí.
4. Los XML que la foto no conoce quedan listados: se emitieron después de
   ella, y alguien tiene que ver si llegaron a SUNAT.
5. Cada secreto abre con la llave maestra de esta máquina, y cada
   certificado abre con su contraseña. Sin eso lo restaurado no firma.
6. La integridad de cada XML y CDR, como `verificar_integridad`.

`revisar_instalacion` hace los puntos 4 a 6 sobre cualquier instalación, y
es lo que usa el ensayo para comparar la restaurada con la original.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import create_engine, func, inspect, select, table
from sqlalchemy.orm import Session

from app.core import respaldo
from app.core.database import crear_tablas
from app.core.secretos import ErrorDeSecreto, descifrar, esta_cifrado
from app.core.usuarios import Usuario
from app.negocios.modelos import Negocio, Serie
from app.tributacion import integridad
from app.tributacion.domain.tiempo import ahora_peru_naive, fecha_emision_peru
from app.tributacion.sunat.firma import CertificadoDigital, ErrorDeFirma

# Lo que guarda cada negocio cifrado con la llave maestra, y cómo se llama
# para quien lee el informe.
SECRETOS_DEL_NEGOCIO = (
    ("llave_cifrada", "llave de acceso de la caja"),
    ("certificado_password_cifrada", "contraseña del certificado"),
    ("sunat_password_cifrada", "clave SOL"),
)


class ErrorDeRestauracion(Exception):
    """El respaldo no sirve, o el destino no se puede usar."""


@dataclass
class Revision:
    """Cómo está una instalación: lo que hay que saber antes de emitir con ella."""

    conteos: dict[str, int]
    hallazgos: list[dict]
    secretos: dict
    certificados: list[dict]
    series: list[dict]

    @property
    def problemas(self) -> list[str]:
        """Lo que impide emitir con esta instalación tal como está."""
        criticos = [_rotulo(h) for h in self.hallazgos if h["severidad"] == integridad.CRITICA]
        return criticos + self.problemas_de_firma

    @property
    def problemas_de_firma(self) -> list[str]:
        """Secretos que no abren y certificados que no sirven: sin esto no se firma."""
        encontrados = [f"no abre con la llave maestra: {s}" for s in self.secretos["no_abren"]]
        encontrados += [
            f"certificado de {c['ruc']}: {c['estado']}"
            for c in self.certificados
            if c["estado"] != "abre"
        ]
        return encontrados

    @property
    def avisos(self) -> list[str]:
        """Lo que no frena la emisión, pero alguien tiene que mirar."""
        encontrados = [_rotulo(h) for h in self.hallazgos if h["severidad"] != integridad.CRITICA]
        if self.secretos["en_claro"]:
            encontrados.append(f"{self.secretos['en_claro']} secreto(s) guardado(s) sin cifrar")
        encontrados += [
            f"certificado de {c['ruc']}: venció el {c['vence']}"
            for c in self.certificados
            if c.get("vencido")
        ]
        return encontrados

    def como_dict(self) -> dict:
        return {
            "conteos": self.conteos,
            "hallazgos": self.hallazgos,
            "secretos": self.secretos,
            "certificados": self.certificados,
            "series": self.series,
            "problemas": self.problemas,
            "problemas_de_firma": self.problemas_de_firma,
            "avisos": self.avisos,
        }


def _rotulo(hallazgo: dict) -> str:
    return " ".join(p for p in (hallazgo["tipo"], hallazgo["ruc"], hallazgo["comprobante"]) if p)


@dataclass
class Informe:
    """Lo que hizo una restauración y en qué estado quedó lo restaurado."""

    foto: dict
    destino: str
    apartado: str | None
    archivos: dict[str, int]
    correlativos_adelantados: list[dict]
    revision: Revision

    @property
    def lista_para_emitir(self) -> bool:
        return not self.revision.problemas

    def como_dict(self) -> dict:
        return {
            "foto": self.foto,
            "destino": self.destino,
            "apartado": self.apartado,
            "archivos": self.archivos,
            "correlativos_adelantados": self.correlativos_adelantados,
            "lista_para_emitir": self.lista_para_emitir,
            "revision": self.revision.como_dict(),
        }


# --- revisar una instalación -------------------------------------------------


def revisar_instalacion(sesion: Session, raiz: Path) -> Revision:
    """Integridad, secretos, certificados y numeración de la instalación en `raiz`."""
    negocios = list(sesion.scalars(select(Negocio).order_by(Negocio.id)))
    return Revision(
        conteos=_conteos(sesion),
        hallazgos=[h.como_dict() for h in integridad.revisar(sesion, raiz=raiz)],
        secretos=_secretos(sesion, negocios),
        certificados=[ficha for n in negocios if (ficha := _certificado(n, raiz))],
        series=_series(sesion, negocios, raiz),
    )


def _conteos(sesion: Session) -> dict[str, int]:
    tablas = sorted(inspect(sesion.get_bind()).get_table_names())
    return {t: sesion.scalar(select(func.count()).select_from(table(t))) for t in tablas}


def _secretos(sesion: Session, negocios: list[Negocio]) -> dict:
    """Cuántos secretos abren con la llave de esta máquina. Nunca los muestra."""
    candidatos = [
        (getattr(negocio, columna), f"{nombre} de {negocio.ruc}")
        for negocio in negocios
        for columna, nombre in SECRETOS_DEL_NEGOCIO
    ]
    candidatos += [
        (usuario.totp_secreto, f"segundo paso de {usuario.correo}")
        for usuario in sesion.scalars(select(Usuario).order_by(Usuario.id))
    ]
    abren, no_abren, en_claro = 0, [], 0
    for valor, nombre in candidatos:
        if not valor:
            continue
        if not esta_cifrado(valor):
            en_claro += 1
            continue
        try:
            descifrar(valor)
        except ErrorDeSecreto:
            no_abren.append(nombre)
        else:
            abren += 1
    return {
        "cifrados": abren + len(no_abren),
        "abren": abren,
        "no_abren": no_abren,
        "en_claro": en_claro,
    }


def _certificado(negocio: Negocio, raiz: Path) -> dict | None:
    """Si el certificado del negocio está y abre con su contraseña."""
    if not negocio.certificado_ruta:
        return None
    ficha = {"ruc": negocio.ruc, "archivo": Path(negocio.certificado_ruta).name}
    ruta = integridad.en_la_instalacion(negocio.certificado_ruta, raiz)
    if not ruta.is_file():
        return {**ficha, "estado": "falta el archivo"}
    try:
        clave = negocio.certificado_password
    except ErrorDeSecreto:
        return {**ficha, "estado": "su contraseña no abre con la llave maestra"}
    try:
        certificado = CertificadoDigital.desde_pfx(ruta, clave)
    except ErrorDeFirma:
        return {**ficha, "estado": "no abre con su contraseña"}
    vence = certificado.vence_el
    return {
        **ficha,
        "estado": "abre",
        "vence": vence.isoformat(),
        "vencido": vence < fecha_emision_peru(),
    }


def _series(sesion: Session, negocios: list[Negocio], raiz: Path) -> list[dict]:
    """En qué número va cada serie, y si el siguiente está libre en el disco."""
    filas = []
    for negocio in negocios:
        en_disco = integridad.xml_en_disco(negocio.ruc, raiz)
        series = sesion.scalars(
            select(Serie).where(Serie.negocio_id == negocio.id).order_by(Serie.tipo, Serie.serie)
        )
        for serie in series:
            siguiente = serie.ultimo_numero + 1
            filas.append(
                {
                    "ruc": negocio.ruc,
                    "tipo": serie.tipo,
                    "serie": serie.serie,
                    "ultimo_numero": serie.ultimo_numero,
                    "siguiente_libre": (serie.tipo, serie.serie, siguiente) not in en_disco,
                }
            )
    return filas


def adelantar_correlativos(sesion: Session, raiz: Path) -> list[dict]:
    """Pone cada serie en el último número que existe, si quedó atrás.

    Solo adelanta, nunca atrasa: un hueco en la numeración SUNAT lo admite,
    un número repetido no.
    """
    ajustes = []
    for negocio in sesion.scalars(select(Negocio).order_by(Negocio.id)):
        series = {
            (fila.tipo, fila.serie): fila
            for fila in sesion.scalars(select(Serie).where(Serie.negocio_id == negocio.id))
        }
        maximos = integridad.ultimos_numeros(sesion, negocio, raiz)
        for (tipo, serie), maximo in sorted(maximos.items()):
            fila = series.get((tipo, serie))
            antes = fila.ultimo_numero if fila else 0
            if maximo <= antes:
                continue
            if fila is None:
                sesion.add(
                    Serie(negocio_id=negocio.id, tipo=tipo, serie=serie, ultimo_numero=maximo)
                )
            else:
                fila.ultimo_numero = maximo
            ajustes.append(
                {"ruc": negocio.ruc, "tipo": tipo, "serie": serie, "antes": antes, "ahora": maximo}
            )
    sesion.commit()
    return ajustes


# --- restaurar ---------------------------------------------------------------


def elegir_foto(desde: Path, nombre: str | None = None) -> respaldo.Foto:
    """La foto pedida, o la más nueva."""
    todas = respaldo.fotos(desde)
    if not todas:
        raise ErrorDeRestauracion(
            f"No hay ninguna foto de la base en {Path(desde) / respaldo.FOTOS}. Sin ella no hay "
            "restauración: los XML solos no traen la numeración, los negocios ni las cuentas."
        )
    if nombre is None:
        return todas[0]
    for foto in todas:
        if foto.nombre == nombre:
            return foto
    disponibles = ", ".join(f.nombre for f in todas[:5])
    raise ErrorDeRestauracion(f"No está la foto {nombre}. Las más nuevas: {disponibles}")


def restaurar(
    desde: Path, hacia: Path, *, foto: str | None = None, reemplazar: bool = False
) -> Informe:
    """Restaura en `hacia` la instalación respaldada en `desde`, y la revisa."""
    desde, hacia = Path(desde), Path(hacia)
    elegida = elegir_foto(desde, foto)
    almacen = elegida.manifiesto.get("almacen") or respaldo.ESPEJO
    if Path(almacen).is_absolute():
        almacen = respaldo.ESPEJO

    with tempfile.TemporaryDirectory(prefix="minat-restaurar-") as temporal:
        base = Path(temporal) / "minat.db"
        _abrir_foto(elegida, base)
        apartado = _apartar_lo_que_haya(hacia, almacen, reemplazar)
        (hacia / "data").mkdir(parents=True, exist_ok=True)
        shutil.copyfile(base, hacia / "data" / "minat.db")
    archivos = _copiar_espejo(desde / respaldo.ESPEJO, hacia / almacen)

    motor = create_engine(f"sqlite:///{(hacia / 'data' / 'minat.db').as_posix()}")
    try:
        # Lo mismo que haría el arranque: las tablas y columnas de esta versión.
        crear_tablas(motor)
        with Session(motor) as sesion:
            ajustes = adelantar_correlativos(sesion, hacia)
            revision = revisar_instalacion(sesion, hacia)
    finally:
        motor.dispose()

    informe = Informe(
        foto={
            "nombre": elegida.nombre,
            "creado_en": elegida.manifiesto["creado_en"],
            "motivo": elegida.motivo,
            "minat_version": elegida.manifiesto.get("minat_version"),
        },
        destino=str(hacia),
        apartado=str(apartado) if apartado else None,
        archivos=archivos,
        correlativos_adelantados=ajustes,
        revision=revision,
    )
    respaldo.escribir_atomico(
        hacia / f"restauracion-{ahora_peru_naive():%Y%m%d-%H%M%S}.json",
        json.dumps(informe.como_dict(), ensure_ascii=False, indent=2).encode("utf-8"),
    )
    return informe


def _abrir_foto(foto: respaldo.Foto, destino: Path) -> None:
    """Descomprime la foto y comprueba que es la que dice su manifiesto."""
    esperado = foto.manifiesto["base"]
    if respaldo.huella(foto.archivo) != esperado.get("sha256_comprimido"):
        raise ErrorDeRestauracion(
            f"La foto {foto.nombre} no coincide con su manifiesto: se dañó o la cambiaron. "
            "Elige otra con --foto."
        )
    try:
        destino.write_bytes(respaldo.abrir(foto))
    except ValueError as error:
        # La llave maestra que falta o no es: eso lo arregla una persona.
        raise ErrorDeRestauracion(f"La foto {foto.nombre}: {error}.") from error
    except (OSError, EOFError) as error:
        raise ErrorDeRestauracion(
            f"La foto {foto.nombre} no se puede descomprimir: {error}"
        ) from error
    if respaldo.huella(destino) != esperado["sha256"]:
        raise ErrorDeRestauracion(f"La base de la foto {foto.nombre} no es la que se respaldó.")
    conexion = sqlite3.connect(destino)
    try:
        resultado = conexion.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        conexion.close()
    if resultado != "ok":
        raise ErrorDeRestauracion(f"La base de la foto {foto.nombre} está dañada: {resultado}")


def _apartar_lo_que_haya(hacia: Path, almacen: str, reemplazar: bool) -> Path | None:
    """Mueve a un costado los datos que ya hay en el destino. Nunca borra."""
    ocupadas = [c for c in (hacia / "data", hacia / almacen) if _tiene_archivos(c)]
    if not ocupadas:
        return None
    if not reemplazar:
        raise ErrorDeRestauracion(
            f"{hacia} ya tiene datos ({', '.join(c.name for c in ocupadas)}). No se escribe "
            "encima: con --reemplazar lo que hay se mueve a antes-de-restaurar-<fecha>, sin "
            "borrar nada."
        )
    apartado = hacia / f"antes-de-restaurar-{ahora_peru_naive():%Y%m%d-%H%M%S}"
    apartado.mkdir(parents=True)
    for carpeta in ocupadas:
        try:
            carpeta.rename(apartado / carpeta.name)
        except OSError as error:
            raise ErrorDeRestauracion(
                f"No se pudo apartar {carpeta}: {error}. Si MINAT está abierto con esa "
                "carpeta, ciérralo y vuelve a intentar."
            ) from error
    return apartado


def _tiene_archivos(carpeta: Path) -> bool:
    return carpeta.is_dir() and any(
        archivo.is_file() and not archivo.name.startswith(".") for archivo in carpeta.rglob("*")
    )


def _copiar_espejo(origen: Path, destino: Path) -> dict[str, int]:
    """Trae del espejo los XML, las constancias y los certificados."""
    copiados = {}
    for cual in (*respaldo.CARPETAS_DEL_ESPEJO, "certificates"):
        fuente = origen / cual
        cuenta = 0
        if fuente.is_dir():
            for archivo in sorted(fuente.rglob("*")):
                if not archivo.is_file() or respaldo.es_de_trabajo(archivo.name):
                    continue
                final = destino / cual / archivo.relative_to(fuente)
                final.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(archivo, final)
                cuenta += 1
        copiados[cual] = cuenta
    return copiados


__all__ = [
    "ErrorDeRestauracion",
    "Informe",
    "Revision",
    "adelantar_correlativos",
    "elegir_foto",
    "restaurar",
    "revisar_instalacion",
]
