"""Revisa si esta instalación está en condiciones de emitir de verdad.

    python -m scripts.revisar_produccion

No prueba el código —para eso están las pruebas— sino la **instalación**:
la configuración, los certificados, los permisos y lo que ya está emitido.
Es lo que hay que correr antes de decir "está listo", y también de vez en
cuando después, porque una instalación se desconfigura sola con el tiempo.

Cada revisión termina en uno de tres estados:

    BIEN     así tiene que estar
    OJO      funciona, pero conviene mirarlo
    GRAVE    no salgas a producción con esto

Devuelve código de salida distinto de cero si hay algo GRAVE, para poder
encadenarlo en un arranque o en un despliegue.
"""

from __future__ import annotations

import json
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import func, select

from app.core import respaldo
from app.core.config import settings
from app.core.database import SesionLocal, crear_tablas
from app.core.secretos import esta_cifrado, hay_llave
from app.negocios.comprobantes import ComprobanteEmitido
from app.negocios.consultas import vigencia_certificado
from app.negocios.modelos import Negocio
from app.tributacion.domain.enums import TipoComprobante
from app.tributacion.domain.tiempo import ahora_peru_naive, fecha_emision_peru
from app.tributacion.sunat.cdr import EstadoComprobante

BIEN, OJO, GRAVE = "BIEN ", " OJO ", "GRAVE"

# Días de plazo para informar las boletas en el resumen diario.
PLAZO_RESUMEN = 7

# Días de plazo de una factura, y de la nota que la corrige, para llegar a
# SUNAT (R.S. 000003-2023/SUNAT). Pasado eso ya no es factura electrónica.
PLAZO_FACTURA = 3


class Revision:
    def __init__(self) -> None:
        self.hallazgos: list[tuple[str, str, str]] = []

    def anotar(self, estado: str, titulo: str, detalle: str = "") -> None:
        self.hallazgos.append((estado, titulo, detalle))

    @property
    def graves(self) -> int:
        return sum(1 for e, _, _ in self.hallazgos if e == GRAVE)

    def lineas(self) -> list[str]:
        ancho = max(len(t) for _, t, _ in self.hallazgos)
        return [
            f"  [{estado}] {titulo.ljust(ancho)}  {detalle}"
            for estado, titulo, detalle in self.hallazgos
        ]

    def imprimir(self) -> None:
        for linea in self.lineas():
            print(linea)


def revisar_ambiente(r: Revision) -> None:
    if settings.SUNAT_ENV.lower().startswith("prod"):
        r.anotar(BIEN, "Ambiente SUNAT", "producción")
    else:
        r.anotar(
            OJO,
            "Ambiente SUNAT",
            f"{settings.SUNAT_ENV}: lo emitido no tiene valor legal",
        )

    if settings.es_desarrollo:
        r.anotar(OJO, "APP_ENV", "development: pon 'production' en el servidor")
        # Con APP_ENV=development el modo depuración está encendido a
        # propósito y no puede quedarse así al pasar a producción: se ignora
        # fuera de desarrollo por diseño. Marcarlo GRAVE acá sería gritar en
        # falso, y un chequeo que exagera se deja de leer.
        r.anotar(OJO, "Modo depuración", "encendido, como corresponde en desarrollo")
    else:
        r.anotar(BIEN, "APP_ENV", settings.APP_ENV)
        if settings.debug_efectivo:  # pragma: no cover - imposible por construcción
            r.anotar(GRAVE, "Modo depuración", "encendido fuera de desarrollo")
        else:
            r.anotar(BIEN, "Modo depuración", "apagado: los errores no revelan el servidor")


def revisar_exposicion(r: Revision) -> None:
    """Cómo está expuesto el servicio a la red."""
    publico = settings.APP_HOST in ("0.0.0.0", "::")  # nosec B104 - se compara, no se escucha
    if not publico:
        r.anotar(BIEN, "Escucha en", f"{settings.APP_HOST}: solo desde esta máquina o el proxy")
    elif settings.APP_PROXY:
        r.anotar(BIEN, "Escucha en", "toda la red, con proxy declarado delante")
    else:
        r.anotar(
            GRAVE,
            "Escucha en",
            "toda la red SIN proxy: las llaves viajarían en claro",
        )

    if settings.APP_PROXY and not publico:
        r.anotar(
            OJO,
            "APP_PROXY",
            "encendido pero escuchando en local: revisa que el proxy exista",
        )
    if settings.APP_PROXY and "*" in settings.APP_PROXY_IPS:
        r.anotar(
            GRAVE,
            "APP_PROXY_IPS",
            "le cree las cabeceras del proxy a cualquiera: pon la IP del proxy",
        )

    if settings.MINAT_RED_LOCAL:
        r.anotar(
            BIEN,
            "Red del local",
            f"por HTTPS en el puerto {settings.MINAT_PUERTO_RED}, con certificado propio",
        )
    else:
        r.anotar(BIEN, "Red del local", "apagada: solo atiende a este equipo")


def revisar_migraciones(r: Revision) -> None:
    """Que la base esté en la última revisión.

    Una instalación con el esquema atrasado falla en cuanto el código nuevo
    toque una columna que allá no existe — y falla emitiendo, que es el
    peor momento.
    """
    # Contra la revisión que el código declara, no contra los archivos de
    # Alembic: la app de escritorio no los lleva y la revisión saldría
    # "ilegible" justo donde más importa.
    from app.core import migracion
    from app.core.database import motor

    ultima = migracion.REVISION_DEL_ESQUEMA
    actual = migracion.revision_de(motor)
    faltan = migracion.faltantes(motor)
    if actual == ultima and not faltan:
        r.anotar(BIEN, "Migraciones", f"al día ({actual})")
    elif faltan:
        r.anotar(GRAVE, "Migraciones", f"faltan en la base: {', '.join(faltan[:4])}")
    else:
        r.anotar(
            GRAVE,
            "Migraciones",
            f"la base está en {actual or 'ninguna revisión'}, el código en {ultima}: "
            "se pone al día sola al arrancar MINAT (con copia previa)",
        )


def revisar_secretos(r: Revision, sesion) -> None:
    negocios = list(sesion.scalars(select(Negocio)))
    if not hay_llave():
        r.anotar(
            GRAVE if len(negocios) > 1 else OJO,
            "Llave maestra",
            "sin configurar: las contraseñas quedan en claro en la base",
        )
    else:
        r.anotar(BIEN, "Llave maestra", "configurada")

    en_claro = [
        n.ruc
        for n in negocios
        if n.certificado_password_cifrada and not esta_cifrado(n.certificado_password_cifrada)
    ]
    if en_claro:
        r.anotar(
            GRAVE,
            "Secretos en la base",
            f"{len(en_claro)} en claro: corre python -m scripts.cifrar_secretos --aplicar",
        )
    elif negocios:
        r.anotar(BIEN, "Secretos en la base", "cifrados")


def revisar_llaves(r: Revision) -> None:
    if not settings.MINAT_ADMIN_KEY:
        r.anotar(OJO, "Panel maestro", "sin MINAT_ADMIN_KEY: está apagado")
    elif len(settings.MINAT_ADMIN_KEY) < 32:
        r.anotar(GRAVE, "Llave de administración", "demasiado corta para ser adivinable")
    else:
        r.anotar(BIEN, "Llave de administración", "presente")


def revisar_respaldo(r: Revision) -> None:
    if not settings.MINAT_RESPALDO_RUTA:
        r.anotar(
            GRAVE,
            "Respaldo",
            "sin configurar: los XML y CDR solo viven en este disco",
        )
        return
    carpeta = Path(settings.MINAT_RESPALDO_RUTA).expanduser()
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
        prueba = carpeta / ".minat-escritura"
        prueba.write_text("ok", encoding="utf-8")
        prueba.unlink()
        r.anotar(BIEN, "Respaldo", f"se puede escribir en {carpeta}")
    except OSError as error:
        r.anotar(GRAVE, "Respaldo", f"configurado pero NO se puede escribir: {error}")
        return
    if not respaldo.sale_del_equipo(carpeta):
        r.anotar(
            OJO,
            "Respaldo",
            "en el mismo disco que los datos y sin sincronizar: si el disco se daña, "
            "se pierde con todo. Apúntalo a OneDrive, Drive o un disco de red",
        )
    try:
        otros = respaldo.permisos_abiertos(carpeta)
    except (respaldo.ErrorDeRespaldo, OSError) as error:
        r.anotar(OJO, "Permisos del respaldo", f"no se pudieron leer: {error}")
    else:
        if otros:
            r.anotar(
                GRAVE if settings.en_produccion else OJO,
                "Permisos del respaldo",
                f"también pueden entrar: {', '.join(otros)}. "
                "Corre python -m scripts.proteger_respaldo --aplicar",
            )
        else:
            r.anotar(BIEN, "Permisos del respaldo", "solo el dueño, MINAT y el sistema")
    if not (settings.MINAT_RESPALDO_CIFRADO and respaldo.llave_de_respaldo()):
        r.anotar(OJO, "Respaldo cifrado", "la foto de la base va SIN cifrar")
    else:
        r.anotar(
            BIEN,
            "Respaldo cifrado",
            "la foto va cifrada: guarda la llave maestra fuera de este equipo, sin ella no se abre",
        )
    revisar_foto_de_la_base(r, carpeta)
    revisar_ensayo_de_restauracion(r)


def revisar_foto_de_la_base(r: Revision, carpeta: Path) -> None:
    """Los XML salen solos al respaldo; sin foto de la base no hay cómo restaurar."""
    foto = respaldo.ultima(carpeta)
    if foto is None:
        r.anotar(
            GRAVE,
            "Foto de la base",
            "no hay ninguna: sin ella no se puede restaurar. Corre python -m scripts.respaldar",
        )
        return
    try:
        with tempfile.TemporaryDirectory() as temporal:
            actual = respaldo.copiar_base(
                respaldo.archivo_de_la_base(), Path(temporal) / "minat.db"
            )
    except respaldo.ErrorDeRespaldo as error:
        r.anotar(OJO, "Foto de la base", str(error))
        return
    cuando = f"{foto.creada_en:%d/%m %H:%M}"
    if actual["sha256"] == foto.manifiesto["base"]["sha256"]:
        r.anotar(BIEN, "Foto de la base", f"al día: la del {cuando} tiene todo")
    elif ahora_peru_naive() - foto.creada_en <= timedelta(hours=2):
        r.anotar(BIEN, "Foto de la base", f"la última es del {cuando}")
    else:
        r.anotar(
            OJO,
            "Foto de la base",
            f"hay cambios sin respaldar desde el {cuando}: ¿MINAT_RESPALDO_MINUTOS en 0?",
        )


def revisar_ensayo_de_restauracion(r: Revision) -> None:
    """Un respaldo que nunca se restauró es una esperanza, no un respaldo."""
    evidencias = sorted(Path("data/archivo/ensayos").glob("restauracion-*.json"))
    if not evidencias:
        r.anotar(
            OJO,
            "Ensayo de restauración",
            "nunca se hizo en este equipo: python -m scripts.ensayo_restauracion",
        )
        return
    ultima = json.loads(evidencias[-1].read_text(encoding="utf-8"))
    cuando = ultima["cuando"][:10]
    if not ultima["comparacion"]["fiel"]:
        r.anotar(GRAVE, "Ensayo de restauración", f"el del {cuando} NO restauró fiel")
    elif ahora_peru_naive().date() - date.fromisoformat(cuando) > timedelta(days=90):
        r.anotar(OJO, "Ensayo de restauración", f"el último es del {cuando}: repetirlo")
    else:
        r.anotar(BIEN, "Ensayo de restauración", f"fiel, el {cuando}")


def revisar_negocios(r: Revision, sesion) -> None:
    negocios = list(sesion.scalars(select(Negocio)))
    if not negocios:
        r.anotar(OJO, "Negocios", "ninguno dado de alta todavía")
        return
    activos = [n for n in negocios if n.activo]
    r.anotar(BIEN, "Negocios", f"{len(negocios)} dado(s) de alta, {len(activos)} activo(s)")

    hoy = fecha_emision_peru()
    for negocio in negocios:
        if not negocio.activo:
            # Desactivado no emite (la llave no autentica): su certificado no
            # es un riesgo para producción.
            r.anotar(BIEN, f"Negocio {negocio.ruc}", "desactivado: no emite")
            continue
        if not negocio.certificado_ruta:
            r.anotar(GRAVE, f"Certificado {negocio.ruc}", "sin cargar: no puede emitir")
            continue
        vigencia = vigencia_certificado(negocio, hoy)
        if vigencia is None:
            r.anotar(GRAVE, f"Certificado {negocio.ruc}", "no se puede abrir (¿contraseña?)")
        elif vigencia["vencido"]:
            r.anotar(GRAVE, f"Certificado {negocio.ruc}", f"VENCIDO el {vigencia['vence']}")
        elif vigencia["dias_restantes"] <= 30:
            r.anotar(
                OJO,
                f"Certificado {negocio.ruc}",
                f"vence en {vigencia['dias_restantes']} día(s)",
            )
        else:
            r.anotar(BIEN, f"Certificado {negocio.ruc}", f"vence en {vigencia['dias_restantes']} d")

        if settings.SUNAT_ENV.lower().startswith("prod") and not (
            negocio.sunat_usuario or settings.SUNAT_USER
        ):
            r.anotar(GRAVE, f"Clave SOL {negocio.ruc}", "falta: no podrá emitir en producción")


def revisar_licencias(r: Revision, sesion) -> None:
    """Si se cobra, y si cada negocio va a poder emitir mañana."""
    from app.core import licencia

    if not settings.exige_licencia:
        if settings.en_produccion:
            r.anotar(
                OJO, "Licencia", "producción SIN exigir licencia (MINAT_EXIGIR_LICENCIA=false)"
            )
        else:
            r.anotar(BIEN, "Licencia", f"no se exige en {settings.SUNAT_ENV}: son pruebas")
        return
    for negocio in sesion.scalars(select(Negocio)):
        estado = licencia.estado_de(negocio)
        if not estado["puede_emitir"]:
            r.anotar(GRAVE, f"Licencia {negocio.ruc}", f"{estado['estado']}: no puede emitir")
        elif estado["estado"] != "al_dia":
            r.anotar(OJO, f"Licencia {negocio.ruc}", f"{estado['estado']}: renovarla ya")
        else:
            r.anotar(BIEN, f"Licencia {negocio.ruc}", "al día")


def revisar_pendientes(r: Revision, sesion) -> None:
    """Lo que ya pasó y sigue sin resolverse."""
    hoy = fecha_emision_peru()

    sin_enviar = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value
            )
        )
        or 0
    )
    if sin_enviar:
        r.anotar(GRAVE, "Comprobantes sin llegar a SUNAT", f"{sin_enviar} pendiente(s)")
    else:
        r.anotar(BIEN, "Comprobantes sin llegar a SUNAT", "ninguno")

    vencidas = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                ComprobanteEmitido.tipo == TipoComprobante.BOLETA.value,
                ComprobanteEmitido.fecha_emision < hoy - timedelta(days=PLAZO_RESUMEN),
                ComprobanteEmitido.resumen_ticket.is_(None),
                ComprobanteEmitido.resumen_diario.is_(None),
                ComprobanteEmitido.estado != EstadoComprobante.RECHAZADO.value,
            )
        )
        or 0
    )
    sin_informar = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                ComprobanteEmitido.tipo == TipoComprobante.BOLETA.value,
                ComprobanteEmitido.fecha_emision < hoy,
                ComprobanteEmitido.resumen_ticket.is_(None),
                ComprobanteEmitido.resumen_diario.is_(None),
                ComprobanteEmitido.estado != EstadoComprobante.RECHAZADO.value,
            )
        )
        or 0
    )
    facturas_vencidas = (
        sesion.scalar(
            select(func.count(ComprobanteEmitido.id)).where(
                ComprobanteEmitido.estado == EstadoComprobante.PENDIENTE.value,
                ComprobanteEmitido.fecha_emision < hoy - timedelta(days=PLAZO_FACTURA),
                (ComprobanteEmitido.tipo == TipoComprobante.FACTURA.value)
                | (
                    (ComprobanteEmitido.tipo == TipoComprobante.NOTA_CREDITO.value)
                    & ComprobanteEmitido.serie.startswith("F")
                ),
            )
        )
        or 0
    )
    # En beta y simulado lo emitido es de prueba: un plazo vencido no es una
    # infracción, y marcarlo GRAVE frenaría al instalador por nada.
    real = settings.en_produccion
    nota = "" if real else f" (son de prueba, {settings.SUNAT_ENV}: sin efecto legal)"
    if facturas_vencidas:
        r.anotar(
            GRAVE if real else OJO,
            "Facturas fuera de plazo",
            f"{facturas_vencidas} pasaron los {PLAZO_FACTURA} días sin llegar a SUNAT{nota}",
        )

    if vencidas:
        r.anotar(
            GRAVE if real else OJO,
            "Boletas fuera de plazo",
            f"{vencidas} pasaron los {PLAZO_RESUMEN} días"
            + (": ya es infracción" if real else nota),
        )
    elif sin_informar:
        r.anotar(OJO, "Boletas sin informar", f"{sin_informar} de días anteriores, en plazo")
    else:
        r.anotar(BIEN, "Boletas sin informar", "ninguna")


def revisar_todo() -> Revision:
    """Corre todas las revisiones sobre esta instalación."""
    crear_tablas()
    revision = Revision()
    sesion = SesionLocal()
    try:
        revisar_ambiente(revision)
        revisar_exposicion(revision)
        revisar_migraciones(revision)
        revisar_secretos(revision, sesion)
        revisar_llaves(revision)
        revisar_respaldo(revision)
        revisar_negocios(revision, sesion)
        revisar_licencias(revision, sesion)
        revisar_pendientes(revision, sesion)
    finally:
        sesion.close()
    return revision


def informe(revision: Revision) -> str:
    """La revisión como texto, igual que la imprime la terminal."""
    lineas = [f"MINAT {settings.APP_VERSION}: revisión de instalación", ""]
    lineas += revision.lineas()
    lineas.append("")
    if revision.graves:
        lineas.append(f"  {revision.graves} punto(s) GRAVE: no salgas a producción así.")
    else:
        lineas.append("  Nada grave. Revisa igual los OJO antes de emitir de verdad.")
    return "\n".join(lineas) + "\n"


def main() -> int:
    revision = revisar_todo()
    print()
    print(informe(revision))
    return 1 if revision.graves else 0


if __name__ == "__main__":
    sys.exit(main())
