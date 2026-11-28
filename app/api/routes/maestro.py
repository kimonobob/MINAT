"""Panel maestro: la cartera completa, detrás de la llave de administración.

Todo lo demás en MINAT parte del negocio autenticado y jamás cruza
inquilinos. Esto es la excepción deliberada: el operador de MINAT necesita
ver los diez —o los mil— negocios a la vez para saber a cuál atender.

Por eso vive detrás de una llave distinta, que no es la de ningún negocio y
que no se guarda en el código: sale de `MINAT_ADMIN_KEY`. Sin esa variable
el panel maestro no existe, y responde 503 en vez de abrirse.

Es además donde se cambia la tasa de IGV de un negocio. Está acá y no en su
propio panel a propósito: la tasa la determina el régimen del contribuyente,
y quien cobra no debería poder bajársela desde la caja.
"""

from __future__ import annotations

import base64
import re
import secrets
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Cookie,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    status,
)
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.dependencias import Sesion
from app.api.routes.sesion import COOKIE as COOKIE_SESION
from app.core import usuarios as usuarios_
from app.core.config import settings
from app.core.usuarios import Permiso
from app.negocios import atencion, interfaces, salon, ticket
from app.negocios.accesos import Accion, accesos_de, anotar
from app.negocios.alta import (
    ErrorDeAlta,
    guardar_certificado,
    revisar_certificado,
    validar_ruc,
)
from app.negocios.consultas import (
    actividad_reciente,
    alertas_de,
    alertas_de_todos,
    buscar_comprobante,
    comprobantes_de_todos,
    ficha_de_negocio,
    listar_comprobantes,
    panorama,
    series_de,
)
from app.negocios.modelos import Negocio, Segmento
from app.negocios.padron import (
    ErrorDeConsulta,
    consultar,
    hay_proveedor,
    segmento_sugerido,
)
from app.negocios.resumenes import listar_resumenes
from app.negocios.servicio import (
    ErrorDeNegocio,
    TasaInvalida,
    asignar_interfaz,
    crear_negocio,
    fijar_tasa_igv,
    programar_tasa_igv,
    rotar_llave,
)
from app.tributacion.domain.enums import (
    Moneda,
    TipoComprobante,
    TipoDocumentoIdentidad,
)
from app.tributacion.domain.money import UNO, factor_desde_porcentaje, money
from app.tributacion.domain.tiempo import fecha_emision_peru
from app.tributacion.sunat.numero_letras import monto_en_letras
from app.tributacion.sunat.representacion import cadena_qr, qr_svg

router = APIRouter(prefix="/maestro", tags=["Panel maestro"])

_SIN_LLAVE = (
    "El panel maestro está deshabilitado: falta MINAT_ADMIN_KEY en el entorno. "
    "Genera una con: python -c \"import secrets; print('minat_admin_' + secrets.token_hex(24))\""
)


@dataclass(frozen=True)
class Alcance:
    """Quién pregunta y hasta dónde llega.

    `negocio_ruc` es el corazón del asunto: si es None, la cuenta ve toda la
    cartera (eres tú, o quien te ayuda desde MINAT); si trae un RUC, la
    cuenta es de ese negocio y solo existe ese negocio para ella.
    """

    correo: str
    negocio_ruc: str | None
    permisos: frozenset

    @property
    def es_de_minat(self) -> bool:
        return self.negocio_ruc is None

    def puede(self, permiso: Permiso) -> bool:
        return permiso in self.permisos


def operador(
    sesion: Sesion,
    authorization: Annotated[str | None, Header()] = None,
    minat_sesion: Annotated[str | None, Cookie(alias=COOKIE_SESION)] = None,
) -> Alcance:
    """Quién entra al panel y con qué alcance. Dos formas, y no dan lo mismo.

    1. **Una cuenta de persona**, por cookie de sesión. Tiene nombre, rol y
       alcance: una cuenta de MINAT ve todo, una de negocio solo el suyo. Es
       lo que hace que el registro pueda decir *quién* miró los datos de un
       contribuyente.

    2. **La llave de administración**, por cabecera. Para lo que no tiene
       persona detrás -un guion, una copia de seguridad, el día que nadie
       pueda entrar- y para el primer arranque. Ve todo; no dice quién es.

    Se prueba primero la sesión: si hay una persona, esa manda.
    """
    usuario = usuarios_.usuario_de_sesion(sesion, minat_sesion)
    if usuario is not None:
        if not usuario.puede(Permiso.VER):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tu cuenta no tiene permiso para ver el panel.",
            )
        # Un negocio no opera hasta activar su segundo factor. Se le deja
        # entrar (la sesión y /sesion/dos-pasos funcionan) pero el panel se
        # le cierra hasta que lo configure: es la seguridad que se pidió.
        if usuario.debe_activar_2fa:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Activa tu segundo factor para continuar.",
            )
        ruc = None
        if usuario.papel.es_de_negocio:
            negocio = sesion.get(Negocio, usuario.negocio_id) if usuario.negocio_id else None
            # Cuenta de negocio todavía sin negocio asignado ("por
            # regularizar"): entra, pero no ve ninguno. Un centinela que no
            # coincide con ningún RUC deja el panel vacío sin código extra.
            ruc = negocio.ruc if negocio is not None else "\x00-sin-negocio"
        return Alcance(
            correo=usuario.correo,
            negocio_ruc=ruc,
            permisos=usuarios_.PERMISOS[usuario.papel],
        )

    esperada = settings.MINAT_ADMIN_KEY
    if not esperada:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=_SIN_LLAVE)

    esquema, _, valor = (authorization or "").partition(" ")
    # compare_digest en vez de ==: el tiempo de un == revela cuántos
    # caracteres acertó quien está probando llaves.
    if esquema.lower() != "bearer" or not secrets.compare_digest(valor.strip(), esperada):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Entra con tu cuenta, o manda la llave de administración.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # La llave ve todo, como una cuenta de MINAT con todos los permisos.
    return Alcance(correo="llave-de-administracion", negocio_ruc=None, permisos=frozenset(Permiso))


Operador = Annotated[Alcance, Depends(operador)]


def _origen(peticion: Request) -> str | None:
    """Desde qué dirección llegó.

    Con un proxy delante esto es la IP del proxy salvo que esté puesto para
    pasar la original. Se anota lo que se ve; pretender que siempre es la
    verdad sería peor que no anotarla.
    """
    return peticion.client.host if peticion.client else None


def _negocio_por_ruc(sesion: Sesion, ruc: str) -> Negocio:
    negocio = sesion.scalar(select(Negocio).where(Negocio.ruc == ruc))
    if negocio is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No hay ningún negocio con RUC {ruc} en MINAT",
        )
    return negocio


def _negocio_en_alcance(sesion: Sesion, ruc: str, alc: Alcance) -> Negocio:
    """El negocio, pero solo si esta cuenta tiene derecho a verlo.

    Para una cuenta de negocio, cualquier RUC que no sea el suyo devuelve
    404, no 403: un 403 confirmaría que ese negocio existe en MINAT, y una
    cuenta de negocio no tiene por qué saber siquiera quién más está.
    """
    if not alc.es_de_minat and alc.negocio_ruc != ruc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No hay ningún negocio con RUC {ruc} en MINAT",
        )
    return _negocio_por_ruc(sesion, ruc)


def _exigir(alc: Alcance, permiso: Permiso) -> None:
    """Corta si la cuenta no tiene un permiso. Para las acciones que escriben."""
    if not alc.puede(permiso):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tu cuenta no puede hacer esto.",
        )


@router.get("/panorama")
def ver_panorama(
    alc: Operador,
    sesion: Sesion,
    dia: Annotated[date | None, Query(description="Por defecto, hoy")] = None,
) -> dict:
    """La cartera en una lectura. Una cuenta de negocio ve solo la suya."""
    return _acotar_panorama(panorama(sesion, dia), alc)


@router.get("/negocios")
def listar_negocios(
    alc: Operador,
    sesion: Sesion,
    dia: date | None = None,
) -> dict:
    """Los negocios visibles para esta cuenta, con su día y sus alertas."""
    datos = _acotar_panorama(panorama(sesion, dia), alc)
    return {"fecha": datos["fecha"], "cantidad": datos["negocios"], "negocios": datos["fichas"]}


def _acotar_panorama(datos: dict, alc: Alcance) -> dict:
    """Deja en el panorama solo lo que esta cuenta puede ver.

    Una cuenta de MINAT lo ve entero; una de negocio, únicamente su ficha.
    """
    if alc.es_de_minat:
        return datos
    fichas = [f for f in datos["fichas"] if f["ruc"] == alc.negocio_ruc]
    return {**datos, "negocios": len(fichas), "fichas": fichas}


@router.get("/negocios/{ruc}")
def ver_negocio(
    ruc: str,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
    dia: date | None = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 50,
) -> dict:
    """Un negocio por dentro: su ficha, sus últimos comprobantes y sus alertas.

    Abrir esto es mirar los datos de un contribuyente que no es uno, así que
    queda anotado. El propio negocio ve ese registro desde su panel: es la
    contrapartida de que sus comprobantes vivan en un servidor ajeno.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    jornada = dia or fecha_emision_peru()
    anotar(sesion, negocio, Accion.VER_FICHA, origen=_origen(peticion))
    return {
        "ficha": ficha_de_negocio(sesion, negocio, jornada),
        "series": series_de(sesion, negocio),
        "actividad": actividad_reciente(sesion, negocio, jornada),
        "resumenes": [fila.como_dict() for fila in listar_resumenes(sesion, negocio)],
        "comprobantes": [
            fila.como_dict() for fila in listar_comprobantes(sesion, negocio, limite=limite)
        ],
        "alertas": [alerta.como_dict() for alerta in alertas_de(sesion, negocio, jornada)],
        "accesos": [acceso.como_dict() for acceso in accesos_de(sesion, negocio)],
    }


class CambioDeTasa(BaseModel):
    """Nueva tasa de IGV de un negocio."""

    model_config = ConfigDict(extra="forbid")

    tasa_igv: Decimal = Field(
        gt=0,
        le=100,
        description=(
            "Porcentaje que va en el comprobante (IGV más IPM), no factor: 18 la general; "
            "10.5 la de restaurantes MYPE en 2026 y 15 en 2027"
        ),
    )
    desde: date | None = Field(
        default=None,
        description="Si es una fecha futura, la tasa empieza a regir sola ese día",
    )


@router.put("/negocios/{ruc}/tasa-igv")
def cambiar_tasa_igv(
    ruc: str,
    cambio: CambioDeTasa,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Cambia la tasa de IGV con la que emite un negocio, de aquí en adelante.

    Lo ya emitido no se toca: cada comprobante conserva la tasa con la que
    se calculó y con la que SUNAT lo aceptó.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    # La tasa la fija MINAT, no el negocio: la determina el régimen del
    # contribuyente, y que el propio local se la baje sería subfacturar.
    # Por eso es lo único de "configurar el negocio" reservado a MINAT.
    if not alc.es_de_minat:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La tasa de IGV la ajusta MINAT, no el negocio.",
        )
    _exigir(alc, Permiso.ADMINISTRAR)
    anterior = negocio.tasa_igv
    if cambio.desde and cambio.desde > fecha_emision_peru():
        try:
            programar_tasa_igv(sesion, negocio, cambio.tasa_igv, cambio.desde)
        except TasaInvalida as error:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
            ) from error
        anotar(
            sesion,
            negocio,
            Accion.CAMBIAR_TASA,
            detalle=f"programada {negocio.tasa_igv_programada:.2f}% desde {cambio.desde:%d/%m/%Y}",
            origen=_origen(peticion),
        )
        return {
            "ruc": negocio.ruc,
            "negocio": negocio.razon_social,
            "tasa_igv": f"{anterior:.2f}",
            "tasa_programada": f"{negocio.tasa_igv_programada:.2f}",
            "desde": cambio.desde.isoformat(),
            "aplica_a": f"los comprobantes que se emitan desde el {cambio.desde:%d/%m/%Y}",
        }
    try:
        nueva = fijar_tasa_igv(sesion, negocio, cambio.tasa_igv)
    except TasaInvalida as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    anotar(
        sesion,
        negocio,
        Accion.CAMBIAR_TASA,
        detalle=f"{anterior:.2f}% -> {nueva:.2f}%",
        origen=_origen(peticion),
    )
    return {
        "ruc": negocio.ruc,
        "negocio": negocio.razon_social,
        "tasa_anterior": f"{anterior:.2f}",
        "tasa_igv": f"{nueva:.2f}",
        "aplica_a": "los comprobantes que se emitan desde ahora",
    }


@router.delete("/negocios/{ruc}/tasa-igv/programada")
def quitar_tasa_programada(ruc: str, alc: Operador, sesion: Sesion, peticion: Request) -> dict:
    """Quita el cambio de tasa programado; la tasa actual sigue igual."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    if not alc.es_de_minat:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La tasa de IGV la ajusta MINAT, no el negocio.",
        )
    _exigir(alc, Permiso.ADMINISTRAR)
    programar_tasa_igv(sesion, negocio, None, None)
    anotar(
        sesion,
        negocio,
        Accion.CAMBIAR_TASA,
        detalle="sin cambio programado",
        origen=_origen(peticion),
    )
    return {"ruc": negocio.ruc, "tasa_igv": f"{negocio.tasa_igv:.2f}", "tasa_programada": None}


class NegocioNuevo(BaseModel):
    """Todo lo que hace falta para que un negocio pueda emitir.

    El certificado viaja en base64 dentro del mismo cuerpo. Podría ir como
    subida multiparte, pero un .pfx pesa unos pocos KB y esto mantiene el
    alta como **una sola operación**: o se da de alta con certificado
    válido, o no se da de alta. Un negocio a medias —creado pero sin poder
    firmar— es peor que ninguno, porque parece que está listo.
    """

    model_config = ConfigDict(extra="forbid")

    ruc: str
    razon_social: str = Field(min_length=3, max_length=1500)
    nombre_comercial: str | None = Field(default=None, max_length=1500)
    direccion: str = Field(min_length=3, max_length=500)
    ubigeo: str = Field(pattern=r"^\d{6}$")
    departamento: str = Field(min_length=2, max_length=100)
    provincia: str = Field(min_length=2, max_length=100)
    distrito: str = Field(min_length=2, max_length=100)

    segmento: Segmento = Segmento.RESTAURANTE
    codigo_establecimiento: str = Field(default="0000", pattern=r"^\d{4}$")
    tasa_igv: Decimal = Field(default=Decimal("18.00"), gt=0, le=100)

    certificado_base64: str = Field(min_length=1)
    certificado_password: str = ""

    # Credenciales SOL del negocio. Vacías en beta —ahí se usan las de
    # prueba— y obligatorias el día que pase a producción.
    sunat_usuario: str | None = Field(default=None, max_length=100)
    sunat_password: str | None = Field(default=None, max_length=200)


class ConfigConsulta(BaseModel):
    """El token del servicio de consulta (Decolecta) que pega el maestro."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, description="Token de Decolecta para RUC/DNI/tipo de cambio")


# URLs estándar de Decolecta: son fijas, así el maestro solo pega el token.
_DECOLECTA = {
    "MINAT_RUC_API_URL": "https://api.decolecta.com/v1/sunat/ruc/full",
    "MINAT_DNI_API_URL": "https://api.decolecta.com/v1/reniec/dni",
    "MINAT_TIPO_CAMBIO_API_URL": "https://api.decolecta.com/v1/tipo-cambio/sunat",
}


def _persistir_en_env(valores: dict[str, str]) -> None:
    """Escribe (o actualiza) claves en el .env de ESTA instalación.

    El .env vive en el directorio de trabajo: en el .exe es MINAT-datos; en
    desarrollo, la raíz del repo. Solo toca las claves dadas; el resto queda.
    """
    ruta = Path(".env")
    lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
    pendientes = dict(valores)
    salida = []
    for linea in lineas:
        cabeza = linea.split("=", 1)[0].strip()
        if cabeza in pendientes:
            salida.append(f"{cabeza}={pendientes.pop(cabeza)}")
        else:
            salida.append(linea)
    for clave, valor in pendientes.items():
        salida.append(f"{clave}={valor}")
    ruta.write_text("\n".join(salida) + "\n", encoding="utf-8")


@router.put("/consulta")
def configurar_consulta(cambio: ConfigConsulta, alc: Operador) -> dict:
    """Activa el autocompletado por RUC/DNI pegando el token de Decolecta.

    El token es tuyo (tu cuenta, tu cupo), así que NO viaja dentro del .exe:
    lo pones tú en cada instalación que administres. Se guarda en el .env de
    esa instalación y se aplica al instante, sin reiniciar.
    """
    if not alc.es_de_minat:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El servicio de consulta lo configura MINAT, no el negocio.",
        )
    # Ser de MINAT no basta: el contador también lo es, y solo mira. Esto
    # escribe en el .env de la instalación.
    _exigir(alc, Permiso.ADMINISTRAR)
    token = cambio.token.strip()
    valores = dict(_DECOLECTA)
    # El mismo token sirve para los tres servicios de Decolecta.
    valores["MINAT_RUC_API_TOKEN"] = token
    valores["MINAT_DNI_API_TOKEN"] = token
    valores["MINAT_TIPO_CAMBIO_API_TOKEN"] = token
    # En caliente (esta corrida) y en el .env (las próximas). Los nombres de
    # los campos de settings son idénticos a las claves del .env.
    for clave, valor in valores.items():
        setattr(settings, clave, valor)
    _persistir_en_env(valores)
    return {"configurado": True, "hay_servicio": hay_proveedor()}


@router.get("/ruc/{ruc}")
def consultar_ruc(ruc: str, alc: Operador, sesion: Sesion) -> dict:
    """Trae los datos del contribuyente para llenar el alta.

    Devuelve 200 con `encontrado: false` en vez de un error cuando no se
    pudo consultar. Es deliberado: esto es una comodidad, no un requisito.
    Si el servicio está caído o no hay token, el alta sigue funcionando
    escribiendo los datos a mano, y la pantalla no debería tratar eso como
    una falla.
    """
    # Consultar el padrón es el primer paso de dar de alta un negocio, así
    # que se reserva a quien puede darlos de alta.
    _exigir(alc, Permiso.CARTERA)
    try:
        c = consultar(sesion, ruc)
    except ErrorDeConsulta as error:
        return {"encontrado": False, "motivo": str(error), "hay_servicio": hay_proveedor()}
    return {
        "encontrado": True,
        "ruc": c.ruc,
        "razon_social": c.razon_social,
        "nombre_comercial": c.nombre_comercial,
        "direccion": c.direccion,
        "ubigeo": c.ubigeo,
        "departamento": c.departamento,
        "provincia": c.provincia,
        "distrito": c.distrito,
        "estado": c.estado,
        "condicion": c.condicion,
        "tipo": c.tipo,
        "actividad_economica": c.actividad_economica,
        # El padrón dice a qué se dedica; de ahí sale el segmento
        # propuesto, para no elegir a mano lo que ya está escrito.
        "segmento": segmento_sugerido(c.actividad_economica),
        # Un contribuyente de baja o no habido no debería estar emitiendo.
        # No bloquea el alta —el dueño sabe su situación mejor que un
        # proveedor— pero se avisa.
        "puede_emitir": c.puede_emitir,
    }


@router.post("/negocios", status_code=status.HTTP_201_CREATED)
def dar_de_alta_negocio(
    negocio_nuevo: NegocioNuevo,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Da de alta un negocio y le deja el certificado listo para emitir.

    El orden de las comprobaciones no es casual: primero lo que se puede
    rechazar sin tocar nada (el RUC), después lo que exige abrir el archivo
    (la contraseña y el titular), y solo al final se escribe.

    Así, un alta que falla no deja rastro: ni un negocio a medias en la
    base, ni un .pfx ajeno ocupando el nombre de ese RUC en disco.
    """
    # Dar de alta negocios es de MINAT, no de un negocio. Una cuenta de
    # negocio que llegara acá no puede crear otros: es justo lo que se pidió.
    _exigir(alc, Permiso.CARTERA)
    try:
        ruc = validar_ruc(negocio_nuevo.ruc)
        revisado = revisar_certificado(
            negocio_nuevo.certificado_base64,
            negocio_nuevo.certificado_password,
            ruc,
        )
    except ErrorDeAlta as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error

    if revisado.vencido:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"El certificado venció el {revisado.vence_el.isoformat()}. "
                "Con un certificado vencido el negocio no puede emitir ni un comprobante: "
                "consigue la renovación antes de darlo de alta."
            ),
        )

    try:
        creado = crear_negocio(
            sesion,
            ruc=ruc,
            razon_social=negocio_nuevo.razon_social.strip(),
            nombre_comercial=(negocio_nuevo.nombre_comercial or "").strip() or None,
            direccion=negocio_nuevo.direccion.strip(),
            ubigeo=negocio_nuevo.ubigeo,
            departamento=negocio_nuevo.departamento.strip().upper(),
            provincia=negocio_nuevo.provincia.strip().upper(),
            distrito=negocio_nuevo.distrito.strip().upper(),
            segmento=negocio_nuevo.segmento,
            codigo_establecimiento=negocio_nuevo.codigo_establecimiento,
            tasa_igv=negocio_nuevo.tasa_igv,
        )
    except (ErrorDeNegocio, TasaInvalida) as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error

    # El certificado se escribe recién ahora: si el alta hubiera fallado,
    # no habría quedado un .pfx huérfano con el nombre de ese RUC.
    ruta = guardar_certificado(revisado, ruc)
    creado.negocio.certificado_ruta = str(ruta)
    creado.negocio.certificado_password = negocio_nuevo.certificado_password
    creado.negocio.sunat_usuario = negocio_nuevo.sunat_usuario
    creado.negocio.sunat_password = negocio_nuevo.sunat_password
    sesion.commit()

    anotar(
        sesion,
        creado.negocio,
        Accion.ALTA,
        detalle=f"Certificado de «{revisado.titular}», vence {revisado.vence_el.isoformat()}",
        origen=_origen(peticion),
    )

    avisos = []
    if revisado.por_vencer:
        avisos.append(
            f"El certificado vence en {revisado.dias_restantes} día(s): "
            "conviene tramitar la renovación ya."
        )
    if not (negocio_nuevo.sunat_usuario and negocio_nuevo.sunat_password):
        avisos.append(
            "Sin clave SOL cargada. En beta no hace falta; en producción, "
            "sin ella el negocio no podrá emitir."
        )

    return {
        "ruc": creado.negocio.ruc,
        "negocio": creado.negocio.razon_social,
        "tasa_igv": f"{creado.negocio.tasa_igv:.2f}",
        "certificado": {
            "titular": revisado.titular,
            "vence": revisado.vence_el.isoformat(),
            "dias_restantes": revisado.dias_restantes,
        },
        "llave": creado.llave,
        "aviso": (
            "La llave se muestra una sola vez: en la base queda solo su huella. "
            "Entrégasela al negocio y guárdala; si se pierde hay que rotarla."
        ),
        "revisar": avisos,
    }


@router.post("/negocios/{ruc}/llave")
def rotar_llave_del_negocio(
    ruc: str,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Le entrega al negocio una llave nueva y anula la anterior.

    Es lo que hay que hacer cuando una llave se filtró: quedó guardada en el
    navegador de un equipo que se vendió, se mandó por WhatsApp, se fue
    alguien del local. La vieja no se puede "recuperar" —de ella solo queda
    la huella— y por eso lo único posible es reemplazarla.

    Corta en seco: **todas las cajas de ese negocio dejan de emitir** hasta
    que se les cargue la nueva. Hacerlo a media hora punta deja al local sin
    poder facturar, así que conviene avisar antes.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    llave = rotar_llave(sesion, negocio)
    anotar(sesion, negocio, Accion.ROTAR_LLAVE, origen=_origen(peticion))
    return {
        "ruc": negocio.ruc,
        "negocio": negocio.razon_social,
        "llave": llave,
        "aviso": (
            "Se muestra una sola vez. La llave anterior dejó de servir: hay que "
            "cargar esta en todas las cajas del negocio para que vuelvan a emitir."
        ),
    }


# --- Los equipos del salón (POS) ---------------------------------------------


class NuevoEquipo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nombre: str = Field(min_length=1, max_length=60)


@router.get("/negocios/{ruc}/equipos")
def equipos_del_salon(ruc: str, alc: Operador, sesion: Sesion) -> dict:
    """Las tablets, monitores y cajas que pueden leer y escribir el salón."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    return {"equipos": [e.como_dict() for e in salon.equipos_de(sesion, negocio)]}


@router.post("/negocios/{ruc}/equipos", status_code=status.HTTP_201_CREATED)
def codigo_para_enlazar(
    ruc: str, datos: NuevoEquipo, alc: Operador, sesion: Sesion, peticion: Request
) -> dict:
    """Un código de un solo uso para enlazar un equipo. Se muestra una vez."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    equipo, codigo = salon.nuevo_codigo(sesion, negocio, datos.nombre)
    anotar(sesion, negocio, Accion.ENLAZAR_EQUIPO, detalle=equipo.nombre, origen=_origen(peticion))
    return {
        "equipo": equipo.como_dict(),
        "codigo": codigo,
        "vence_en": equipo.codigo_vence_en.isoformat(),
        "aviso": (
            f"Se escribe en el equipo, en la portada del sistema del local. Vale una sola vez "
            f"y vence en {salon.MINUTOS_DEL_CODIGO} minutos."
        ),
    }


@router.delete("/negocios/{ruc}/equipos/{equipo_id}")
def quitar_equipo(
    ruc: str, equipo_id: int, alc: Operador, sesion: Sesion, peticion: Request
) -> dict:
    """Le quita el permiso a un equipo: su llave deja de servir en el acto."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    equipo = sesion.get(salon.EquipoDelLocal, equipo_id)
    if equipo is None or equipo.negocio_id != negocio.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ese equipo no existe.")
    salon.quitar(sesion, equipo)
    anotar(sesion, negocio, Accion.QUITAR_EQUIPO, detalle=equipo.nombre, origen=_origen(peticion))
    return {"equipo": equipo.como_dict()}


# --- Panel maestro: generar códigos desde la consola (solo con la llave) ---


def _exigir_maestro_con_llave(alc: Alcance) -> None:
    from app.core import firma

    if not alc.es_de_minat:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="El panel maestro es solo para MINAT.",
        )
    if not firma.hay_llave():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Esta máquina no tiene la llave de firma. Generar códigos y licencias "
                "es solo desde la máquina del maestro, donde vive la llave privada."
            ),
        )


@router.get("/taller")
def estado_del_taller(alc: Operador) -> dict:
    """¿Esta instalación puede generar códigos? (o sea, ¿tiene la llave?)."""
    from app.core import firma

    return {"es_maestro": alc.es_de_minat, "puede_firmar": alc.es_de_minat and firma.hay_llave()}


class GenerarActivacion(BaseModel):
    """Los datos de la cuenta maestra que se va a crear en otra instalación."""

    model_config = ConfigDict(extra="forbid")

    correo: str = Field(min_length=3)
    nombre: str = Field(default="Administrador", max_length=120)
    clave: str = Field(min_length=1)


@router.post("/generar/activacion")
def generar_codigo_activacion(datos: GenerarActivacion, alc: Operador) -> dict:
    """Genera un código de activación firmado, desde el panel maestro.

    Es lo que antes se hacía por línea de comandos: ahora el maestro lo saca
    con un clic. Solo funciona en la máquina que tiene la llave privada.
    """
    from app.core import activacion
    from app.core.usuarios import ErrorDeUsuario, revisar_correo

    _exigir_maestro_con_llave(alc)
    try:
        correo = revisar_correo(datos.correo)
        token = activacion.generar_token(correo, datos.nombre, datos.clave)
    except ErrorDeUsuario as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    return {"token": token, "correo": correo}


class GenerarNegocio(BaseModel):
    """Un negocio y la cuenta de su dueño, para provisionar una instalación."""

    model_config = ConfigDict(extra="forbid")

    ruc: str = Field(min_length=8, max_length=11)
    razon_social: str = Field(min_length=2, max_length=1500)
    nombre_comercial: str | None = Field(default=None, max_length=1500)
    usuario: str = Field(min_length=3, description="Nombre de usuario del dueño")
    nombre: str = Field(default="Dueño del negocio", max_length=120)
    clave: str = Field(min_length=1)
    # Opcionales: van dentro del paquete para que el local no configure nada.
    certificado_base64: str | None = Field(default=None)
    certificado_password: str = ""
    incluir_config: bool = Field(
        default=True, description="Mandar tu token de consulta y origen de actualizaciones"
    )


@router.post("/generar/negocio")
def generar_codigo_negocio(datos: GenerarNegocio, alc: Operador) -> dict:
    """Genera el código que crea un negocio y su dueño en una instalación nueva.

    Es la forma en que el maestro da de alta un local: un solo código con el
    negocio y la cuenta con la que entra su dueño (usuario + contraseña). El
    dueño entra a lo suyo, nunca como dueño de MINAT.
    """
    from app.core import activacion, entorno
    from app.core.usuarios import ErrorDeUsuario, revisar_correo

    _exigir_maestro_con_llave(alc)
    try:
        usuario = revisar_correo(datos.usuario)
        negocio = {
            "ruc": datos.ruc.strip(),
            "razon_social": datos.razon_social.strip(),
            "nombre_comercial": (datos.nombre_comercial or "").strip() or None,
            "interfaz": "restaurante",
        }
        cert = None
        if datos.certificado_base64:
            # Se valida ACÁ, antes de empaquetarlo: mandar un certificado que
            # no abre solo se descubriría en la máquina del negocio.
            try:
                revisar_certificado(
                    datos.certificado_base64, datos.certificado_password, negocio["ruc"]
                )
            except ErrorDeAlta as error:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
                ) from error
            cert = {"pfx_b64": datos.certificado_base64, "clave": datos.certificado_password}
        token = activacion.generar_negocio_token(
            negocio,
            usuario,
            datos.nombre,
            datos.clave,
            certificado=cert,
            config=entorno.config_que_viaja() if datos.incluir_config else None,
        )
    except ErrorDeUsuario as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error

    # Con certificado adentro el paquete no es para copiar y pegar: se deja
    # como archivo, que es lo que se manda por WhatsApp o en un USB.
    archivo = _guardar_paquete(negocio["ruc"], token)
    return {
        "token": token,
        "usuario": usuario,
        "ruc": negocio["ruc"],
        "archivo": str(archivo) if archivo else None,
        "lleva_certificado": cert is not None,
        "lleva_config": bool(datos.incluir_config),
    }


def _guardar_paquete(ruc: str, token: str) -> Path | None:
    """Deja el paquete como archivo .minat, de preferencia en el Escritorio."""
    nombre = f"MINAT-{ruc}.minat"
    for carpeta in (Path.home() / "Desktop", Path.home() / "Escritorio", Path.cwd()):
        try:
            if carpeta.is_dir():
                destino = carpeta / nombre
                destino.write_text(token, encoding="utf-8")
                return destino
        except OSError:
            continue
    return None


class GenerarLicencia(BaseModel):
    """Para qué negocio y por cuánto tiempo se emite la licencia."""

    model_config = ConfigDict(extra="forbid")

    ruc: str = Field(min_length=8, max_length=11)
    meses: int = Field(default=1, ge=1, le=60)


@router.post("/generar/licencia")
def generar_codigo_licencia(datos: GenerarLicencia, alc: Operador) -> dict:
    """Genera una licencia firmada desde el panel maestro (renovar la mensualidad)."""
    from datetime import date, timedelta

    from app.core import licencia

    _exigir_maestro_con_llave(alc)
    hasta = date.today() + timedelta(days=30 * datos.meses)
    token = licencia.generar_token(datos.ruc.strip(), hasta)
    return {"token": token, "ruc": datos.ruc.strip(), "hasta": hasta.isoformat()}


@router.get("/contabilidad")
def tablero_contable(
    alc: Operador,
    sesion: Sesion,
    periodo: Annotated[str, Query(pattern="^(hoy|semana|mes|anio)$")] = "mes",
) -> dict:
    """Las cifras del período: ventas, base imponible, IGV y cómo va la cosa.

    Lo que ve cada quien sale del alcance, no de un parámetro: MINAT ve la
    suma de toda la cartera y el desglose por negocio; una cuenta de negocio
    ve únicamente lo suyo. No hay forma de pedir "los números del vecino".
    """
    from app.negocios import contabilidad

    _exigir(alc, Permiso.VER)
    if alc.es_de_minat:
        ids = None  # toda la cartera
        con_negocios = True
    else:
        negocio = sesion.scalar(select(Negocio).where(Negocio.ruc == alc.negocio_ruc))
        # Cuenta de negocio sin negocio asignado: no hay números que mostrar.
        ids = [negocio.id] if negocio else []
        con_negocios = False

    datos = contabilidad.tablero(sesion, ids, periodo, con_negocios=con_negocios)
    datos["es_de_minat"] = alc.es_de_minat
    return datos


@router.get("/interfaces")
def catalogo_de_interfaces(alc: Operador) -> dict:
    """El catálogo de interfaces que MINAT puede enlazar a un negocio.

    Son los sistemas que diseña el equipo de MINAT -el del restaurante, y
    los que vengan-. La lista es la misma para todos; asignarla es lo que
    cambia por negocio.
    """
    return {"interfaces": [interfaces.como_dict(i) for i in interfaces.catalogo()]}


class AsignarInterfaz(BaseModel):
    """Qué interfaz se le enlaza a un negocio (vacío = ninguna)."""

    model_config = ConfigDict(extra="forbid")

    interfaz: str | None = Field(default=None, description="Clave del catálogo, o null para quitar")


@router.put("/negocios/{ruc}/interfaz")
def enlazar_interfaz(
    ruc: str,
    cambio: AsignarInterfaz,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Enlaza (o quita) el sistema que el dueño abre desde su panel.

    Es de MINAT: el catálogo son productos que arma el equipo, y quién usa
    cuál lo decide quien administra la cartera, no el propio negocio.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    if not alc.es_de_minat:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La interfaz la asigna MINAT, no el negocio.",
        )
    _exigir(alc, Permiso.CARTERA)
    try:
        clave = asignar_interfaz(sesion, negocio, cambio.interfaz)
    except ErrorDeNegocio as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    anotar(sesion, negocio, Accion.ASIGNAR_INTERFAZ, origen=_origen(peticion))
    return {
        "ruc": negocio.ruc,
        "interfaz": interfaces.como_dict(interfaces.obtener(clave)),
    }


@router.get("/negocios/{ruc}/conexion")
def conexion_de_la_caja(
    ruc: str,
    alc: Operador,
    sesion: Sesion,
) -> dict:
    """Le entrega a quien abre la interfaz lo justo para conectar su caja.

    Devuelve la llave del negocio -descifrada, porque la sesión ya está
    autenticada y con alcance sobre ESTE negocio- para que la caja empiece
    a emitir sin que nadie la pegue a mano. No es un endpoint público: quien
    lo llama ya demostró que puede administrar este negocio.

    La llave sale por el cuerpo de una petición autenticada, nunca en la
    URL: así no queda en el historial del navegador ni en un log de accesos.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    if not interfaces.existe(negocio.interfaz):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este negocio no tiene una interfaz asignada todavía.",
        )
    return {
        "ruc": negocio.ruc,
        "nombre": negocio.razon_social,
        "nombre_comercial": negocio.nombre_comercial,
        "llave": negocio.llave,
        "url": "",  # mismo origen que sirvió la página: MINAT en /local
        "interfaz": interfaces.como_dict(interfaces.obtener(negocio.interfaz)),
    }


def _enlace_de_red_a_la_interfaz(negocio: Negocio, peticion: Request) -> str | None:
    """La dirección de RED (no localhost) para abrir el sistema del negocio.

    Es la que va en el QR: la tablet no puede usar `127.0.0.1` -eso sería
    ella misma-, necesita la IP de esta PC en el wifi. Se arma con la marca
    del negocio para que abra ya personalizada; la llave NO viaja acá.
    """
    from urllib.parse import urlencode

    from app.core.red import ip_de_la_red

    ip = ip_de_la_red()
    if not ip:
        return None
    puerto = peticion.url.port or (443 if peticion.url.scheme == "https" else 80)
    interfaz = interfaces.obtener(negocio.interfaz)
    base = interfaz.base if interfaz else "/local"
    marca = negocio.nombre_comercial or negocio.razon_social
    params = urlencode({"negocio": marca, "ruc": negocio.ruc})
    return f"http://{ip}:{puerto}{base}/?{params}"


@router.get("/negocios/{ruc}/qr")
def qr_para_la_tablet(
    ruc: str,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> Response:
    """Un código QR con el enlace de red del sistema de este negocio.

    Se muestra en la pantalla de la PC; el mozo lo escanea con el celular y
    entra directo, sin teclear ninguna IP. Es la cura del "no me puedo
    conectar": el enlace correcto -con la IP del wifi, no localhost- va
    dentro del código.

    Devuelve un SVG: se ve nítido a cualquier tamaño y no pesa nada.
    """
    import segno

    negocio = _negocio_en_alcance(sesion, ruc, alc)
    enlace = _enlace_de_red_a_la_interfaz(negocio, peticion)
    if not enlace:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Esta PC no está en ninguna red wifi: no hay dirección que poner en el QR.",
        )
    import io

    buffer = io.BytesIO()
    segno.make(enlace, error="m").save(buffer, kind="svg", scale=6, border=2)
    return Response(content=buffer.getvalue(), media_type="image/svg+xml")


class VerSecretos(BaseModel):
    """La contraseña del propio usuario, para destapar las credenciales."""

    model_config = ConfigDict(extra="forbid")

    contrasena: str = Field(min_length=1, description="Tu contraseña de acceso a MINAT")


@router.post("/negocios/{ruc}/secretos")
def ver_secretos_del_negocio(
    ruc: str,
    cuerpo: VerSecretos,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
    minat_sesion: Annotated[str | None, Cookie(alias=COOKIE_SESION)] = None,
) -> dict:
    """Destapa las credenciales del negocio, tras re-pedir la contraseña.

    Son las que dejan cobrar y emitir: la llave de acceso de la caja, la
    Clave SOL con la que MINAT habla con SUNAT, y la clave del certificado.
    Verlas es tenerlas, así que no basta con tener la sesión abierta -eso lo
    tendría cualquiera que agarre el equipo con la pantalla sin bloquear-:
    hay que volver a demostrar que eres tú, escribiendo tu contraseña.

    Queda anotado en el registro del negocio: mirar un secreto es un evento,
    no una consulta cualquiera.
    """
    # Debe haber una PERSONA detrás: la llave de administración no tiene
    # contraseña que re-verificar, así que por esta puerta no destapa nada.
    usuario = usuarios_.usuario_de_sesion(sesion, minat_sesion)
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Entra con tu cuenta para ver las credenciales.",
        )

    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)

    if not usuarios_.verificar_contrasena(cuerpo.contrasena, usuario.contrasena_hash):
        # No se distingue de "contraseña incorrecta" en otras puertas: no se
        # confirma ni se niega nada más que eso.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Contraseña incorrecta.",
        )

    anotar(sesion, negocio, Accion.VER_SECRETOS, origen=_origen(peticion))

    clave_sol = None
    if negocio.sunat_usuario or negocio.sunat_password:
        clave_sol = {"usuario": negocio.sunat_usuario, "password": negocio.sunat_password}

    return {
        "ruc": negocio.ruc,
        "llave": negocio.llave,
        "clave_sol": clave_sol,
        "certificado_password": negocio.certificado_password,
    }


class RenovarCertificado(BaseModel):
    """El certificado nuevo de un negocio que ya está dado de alta."""

    model_config = ConfigDict(extra="forbid")

    certificado_base64: str = Field(min_length=1)
    certificado_password: str = ""


@router.put("/negocios/{ruc}/certificado")
def renovar_certificado_del_negocio(
    ruc: str,
    cambio: RenovarCertificado,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Reemplaza el certificado digital de un negocio que ya existe.

    Los certificados de SUNAT vencen cada año, así que esto no es un extra:
    sin poder renovarlo, un negocio dado de alta se quedaría sin poder
    emitir el día que caduque. Se valida igual que en el alta -que abra con
    esa clave, que sea de ESE RUC, que no esté vencido- y solo si pasa todo
    se escribe encima del anterior.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    try:
        revisado = revisar_certificado(cambio.certificado_base64, cambio.certificado_password, ruc)
    except ErrorDeAlta as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    if revisado.vencido:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"El certificado venció el {revisado.vence_el.isoformat()}. "
                "Renovar con uno ya vencido no sirve de nada: consigue el vigente."
            ),
        )

    ruta = guardar_certificado(revisado, ruc)
    negocio.certificado_ruta = str(ruta)
    negocio.certificado_password = cambio.certificado_password
    sesion.commit()
    anotar(
        sesion,
        negocio,
        Accion.RENOVAR_CERTIFICADO,
        detalle=f"Vence {revisado.vence_el.isoformat()}",
        origen=_origen(peticion),
    )
    return {
        "ruc": negocio.ruc,
        "certificado": {
            "titular": revisado.titular,
            "vence": revisado.vence_el.isoformat(),
            "dias_restantes": revisado.dias_restantes,
        },
    }


class ClaveSol(BaseModel):
    """Las credenciales SOL del negocio, con las que MINAT emite a SUNAT."""

    model_config = ConfigDict(extra="forbid")

    sunat_usuario: str = Field(min_length=1, max_length=100)
    sunat_password: str = Field(min_length=1, max_length=200)


@router.put("/negocios/{ruc}/clave-sol")
def cargar_clave_sol(
    ruc: str,
    cambio: ClaveSol,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Carga o cambia la Clave SOL con la que el negocio emite en producción.

    En beta se usan las credenciales de prueba de SUNAT y esto no hace
    falta; para pasar a producción, sin la Clave SOL propia el negocio no
    puede enviar ni un comprobante. Se guarda cifrada, como los demás
    secretos.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    negocio.sunat_usuario = cambio.sunat_usuario.strip()
    negocio.sunat_password = cambio.sunat_password
    sesion.commit()
    anotar(sesion, negocio, Accion.CARGAR_CLAVE_SOL, origen=_origen(peticion))
    return {"ruc": negocio.ruc, "sunat_usuario": negocio.sunat_usuario}


class CargarLicencia(BaseModel):
    """El código de licencia que el negocio recibió para renovar."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1, description="El código MINATLIC1... que entrega MINAT")


@router.put("/negocios/{ruc}/licencia")
def cargar_licencia(
    ruc: str,
    cambio: CargarLicencia,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
) -> dict:
    """Carga la licencia (suscripción) del negocio a partir del código.

    Es lo que hace el dueño cuando paga y MINAT le pasa un código nuevo: lo
    pega acá y su negocio vuelve a poder emitir hasta la nueva fecha. Se
    verifica la firma y que sea de ESTE RUC antes de guardar; un código
    inventado o de otro negocio se rechaza.
    """
    from app.core import licencia as lic

    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    try:
        valida = lic.verificar_token(cambio.token, ruc=negocio.ruc)
    except lic.ErrorDeLicencia as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error

    negocio.licencia_token = cambio.token.strip()
    negocio.licencia_hasta = valida.hasta
    sesion.commit()
    anotar(
        sesion,
        negocio,
        Accion.CARGAR_LICENCIA,
        detalle=f"Vigente hasta {valida.hasta.isoformat()}",
        origen=_origen(peticion),
    )
    return {"ruc": negocio.ruc, "licencia": lic.estado_de(negocio)}


# --- Actualizaciones (OTA firmadas, desde GitHub) --------------------------


@router.get("/actualizacion")
def revisar_actualizacion(alc: Operador) -> dict:
    """¿Hay una versión más nueva publicada? La revisa y la describe.

    No falla la pantalla si no se puede consultar (sin internet, repo sin
    configurar): devuelve `disponible: false` con el motivo, para que la
    consola lo muestre suave en vez de un error rojo.
    """
    from app.core import actualizacion as act

    _exigir(alc, Permiso.ADMINISTRAR)
    base = {
        "version_actual": settings.APP_VERSION,
        # Para que la pantalla pueda ofrecer configurarla si falta.
        "fuente_url": settings.MINAT_ACTUALIZACION_URL,
        "fuente_repo": settings.MINAT_REPO_ACTUALIZACIONES,
    }
    try:
        nueva = act.revisar()
    except act.ErrorDeActualizacion as error:
        # `revisado` separa dos cosas que se ven iguales desde afuera: estar
        # al día, y no haber podido preguntar. Sin esa distinción la consola
        # diría "al día" cuando en realidad se quedó sin internet, que es
        # justo la mentira que hace que alguien no actualice nunca.
        return {**base, "disponible": False, "revisado": False, "motivo": str(error)}
    if nueva is None:
        return {
            **base,
            "disponible": False,
            "revisado": True,
            "motivo": "Ya estás en la última versión.",
        }
    return {
        **base,
        "disponible": True,
        "revisado": True,
        "version": nueva.version,
        "notas": nueva.notas,
        "hay_interfaz": nueva.hay_interfaz,
        "hay_motor": nueva.hay_motor,
    }


class FuenteDeActualizaciones(BaseModel):
    """De dónde baja las actualizaciones ESTA instalación.

    Un solo campo: quien lo llena no tiene por qué saber que hay dos formas.
    """

    model_config = ConfigDict(extra="forbid")

    origen: str = Field(
        default="", description='"usuario/repo" de GitHub, o http://IP:puerto de un servidor'
    )


# "dueño/repo" de GitHub: dos trozos separados por una sola barra.
_REPO_GITHUB = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


@router.put("/actualizacion/fuente")
def configurar_fuente_de_actualizaciones(cambio: FuenteDeActualizaciones, alc: Operador) -> dict:
    """Apunta esta instalación a dónde buscar sus actualizaciones.

    Acepta las dos formas y decide sola cuál es: un repositorio de GitHub
    (`kimonobob/MINAT`) o la dirección de un servidor (`http://IP:9000`).
    Pedirle a alguien que distinga entre ambas sería trasladarle un detalle
    nuestro.

    Lo puede hacer quien administra el negocio, no solo MINAT, y eso es
    seguro: los paquetes van FIRMADOS. Apuntar a otro sitio no permite colar
    nada -de ahí solo puede venir una actualización legítima de MINAT, o
    ninguna-.
    """
    from app.core import actualizacion, entorno

    _exigir(alc, Permiso.ADMINISTRAR)
    origen = cambio.origen.strip().rstrip("/")

    if not origen:  # vaciar: se apaga el actualizador
        valores = {"MINAT_ACTUALIZACION_URL": "", "MINAT_REPO_ACTUALIZACIONES": ""}
    elif origen.startswith(("http://", "https://")):
        # La firma cuida lo que se instala; esto cuida a dónde va el servidor.
        motivo = actualizacion.motivo_para_no_ir(origen)
        if motivo:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Esa dirección no sirve como fuente de actualizaciones: {motivo}.",
            )
        valores = {"MINAT_ACTUALIZACION_URL": origen, "MINAT_REPO_ACTUALIZACIONES": ""}
    elif _REPO_GITHUB.match(origen):
        valores = {"MINAT_ACTUALIZACION_URL": "", "MINAT_REPO_ACTUALIZACIONES": origen}
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "No reconozco ese origen. Escribe un repositorio de GitHub "
                "(kimonobob/MINAT) o una dirección que empiece con http://"
            ),
        )

    entorno.guardar(valores)
    return {
        "url": valores["MINAT_ACTUALIZACION_URL"],
        "repo": valores["MINAT_REPO_ACTUALIZACIONES"],
        "configurada": bool(origen),
    }


@router.post("/actualizacion/interfaz")
def aplicar_actualizacion_interfaz(alc: Operador, peticion: Request) -> dict:
    """Baja y aplica la interfaz nueva. Sin reiniciar: son archivos."""
    from pathlib import Path

    from app.core import actualizacion as act

    _exigir(alc, Permiso.ADMINISTRAR)
    if not settings.MINAT_POS_RUTA:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No hay una interfaz instalada (falta MINAT_POS_RUTA).",
        )
    try:
        nueva = act.revisar()
        if nueva is None or not nueva.hay_interfaz:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No hay una interfaz nueva para aplicar.",
            )
        act.aplicar_interfaz(nueva, Path(settings.MINAT_POS_RUTA).expanduser())
    except act.ErrorDeActualizacion as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return {"aplicada": True, "version": nueva.version}


@router.post("/actualizacion/motor")
def preparar_actualizacion_motor(alc: Operador) -> dict:
    """Baja el motor nuevo y lo deja listo. Se aplica al reiniciar MINAT.

    Un programa no se puede reemplazar a sí mismo en marcha, así que el .exe
    nuevo queda al lado con un ayudante que lo instala cuando MINAT cierra.
    """
    import sys
    from pathlib import Path

    from app.core import actualizacion as act

    _exigir(alc, Permiso.ADMINISTRAR)
    if not getattr(sys, "frozen", False):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El motor solo se actualiza en la app de escritorio (.exe), no en desarrollo.",
        )
    try:
        nueva = act.revisar()
        if nueva is None or not nueva.hay_motor:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="No hay un motor nuevo para instalar.",
            )
        bat = act.preparar_motor(nueva, Path(sys.executable))
    except act.ErrorDeActualizacion as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    except OSError as error:
        # Sin permiso de escritura junto al .exe (típico de una instalación
        # en «Archivos de programa»): se dice claro en vez de fallar mudo.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "No se pudo dejar la actualización junto al programa: esta instalación "
                "está en una carpeta protegida por Windows. Reinstala MINAT con el "
                "instalador nuevo (se instala por usuario) y desde ahí se actualiza solo."
            ),
        ) from error

    # Se lanza el ayudante y MINAT se cierra: el .bat espera a que el proceso
    # desaparezca, reemplaza el programa y lo vuelve a abrir. El cierre se
    # agenda un instante DESPUÉS de responder, para que la pantalla alcance a
    # mostrar el aviso antes de que se apague todo.
    _lanzar_y_cerrar(bat)
    return {
        "preparada": True,
        "version": nueva.version,
        "instruccion": (
            f"Instalando la versión {nueva.version}. MINAT se cerrará y volverá a "
            "abrirse solo en unos segundos."
        ),
    }


def _lanzar_y_cerrar(bat: Path) -> None:
    """Arranca el ayudante de actualización y programa el cierre de MINAT."""
    import os
    import subprocess
    import threading

    banderas = 0
    if hasattr(subprocess, "DETACHED_PROCESS"):
        # Que sobreviva al cierre de MINAT: es quien hace el reemplazo.
        banderas = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    # El script lo acaba de escribir MINAT; no viene de fuera.
    subprocess.Popen(
        ["cmd", "/c", str(bat)],
        cwd=str(bat.parent),
        creationflags=banderas,
        close_fds=True,
    )
    threading.Timer(1.5, lambda: os._exit(0)).start()


@router.get("/negocios/{ruc}/accesos")
def ver_accesos(
    ruc: str,
    alc: Operador,
    sesion: Sesion,
    limite: Annotated[int, Query(ge=1, le=500)] = 100,
) -> dict:
    """Quién tocó los datos de este negocio, y qué hizo.

    Consultar el historial no se anota: si lo hiciera, cada lectura crearía
    una entrada nueva y el registro se llenaría de sí mismo.
    """
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    filas = accesos_de(sesion, negocio, limite=limite)
    return {
        "ruc": negocio.ruc,
        "cantidad": len(filas),
        "accesos": [acceso.como_dict() for acceso in filas],
    }


@router.get("/comprobantes")
def listar_todo(
    alc: Operador,
    sesion: Sesion,
    desde: date | None = None,
    hasta: date | None = None,
    estado: Annotated[
        str | None,
        Query(description="aceptado, aceptado_con_observaciones, rechazado o pendiente"),
    ] = None,
    tipo: Annotated[str | None, Query(description="01 factura, 03 boleta")] = None,
    ruc: Annotated[str | None, Query(description="Acotar a un negocio")] = None,
    limite: Annotated[int, Query(ge=1, le=500)] = 200,
    desplazamiento: Annotated[int, Query(ge=0)] = 0,
) -> dict:
    """Comprobantes de la cartera. Una cuenta de negocio ve solo los suyos."""
    if not alc.es_de_minat:
        ruc = alc.negocio_ruc  # una cuenta de negocio no puede mirar otros
    filas = comprobantes_de_todos(
        sesion,
        desde=desde,
        hasta=hasta,
        estado=estado,
        tipo=tipo,
        ruc=ruc,
        limite=limite,
        desplazamiento=desplazamiento,
    )
    return {
        "cantidad": len(filas),
        "comprobantes": [
            {
                **comprobante.como_dict(),
                "negocio": {"ruc": negocio.ruc, "nombre": negocio.razon_social},
            }
            for comprobante, negocio in filas
        ],
    }


@router.get("/alertas")
def listar_alertas(
    alc: Operador,
    sesion: Sesion,
    dia: date | None = None,
    incluir_pospuestas: bool = False,
) -> dict:
    """La bandeja de trabajo: todo lo que requiere acción, de lo más grave a lo menos.

    Las pospuestas no salen hasta que llegue su fecha, pero se cuentan
    aparte: una bandeja vacía porque no hay nada que hacer y una bandeja
    vacía porque se pospuso todo son dos situaciones muy distintas.
    """
    encontradas = alertas_de_todos(sesion, dia or fecha_emision_peru())
    if not alc.es_de_minat:
        encontradas = [a for a in encontradas if a.negocio_ruc == alc.negocio_ruc]
    pospuestas = [a for a in encontradas if a.silenciada]
    visibles = encontradas if incluir_pospuestas else [a for a in encontradas if not a.silenciada]
    return {
        "cantidad": len(visibles),
        "pospuestas": len(pospuestas),
        "alertas": [a.como_dict() for a in visibles],
    }


class AnotacionDeAlerta(BaseModel):
    """Lo que el operador decide sobre una alerta.

    Los tres campos son opcionales y se distinguen de «mandado en blanco»:
    mandar `asignado_a: null` desasigna, no mandarlo deja lo que hubiera.
    Sin esa diferencia no habría forma de deshacer nada.
    """

    model_config = ConfigDict(extra="forbid")

    clave: str = Field(min_length=1, max_length=120)
    asignado_a: str | None = Field(default=None, max_length=120)
    nota: str | None = Field(default=None, max_length=500)
    pospuesta_hasta: date | None = None


@router.post("/negocios/{ruc}/alertas/atencion")
def anotar_alerta(
    ruc: str,
    cuerpo: AnotacionDeAlerta,
    operador_llave: Operador,
    sesion: Sesion,
    quien_dice: Annotated[str | None, Header(alias="X-Operador")] = None,
) -> dict:
    """Asigna o pospone una alerta. Nunca la da por resuelta.

    Una alerta de MINAT es una regla sobre la base, no una fila: se apaga
    cuando el hecho deja de ser cierto y no antes. Lo que se guarda acá es
    quién se ocupa y hasta cuándo se acordó no mirarla — y si se pospone,
    por qué.
    """
    negocio = _negocio_en_alcance(sesion, ruc, operador_llave)
    _exigir(operador_llave, Permiso.ATENDER)
    presentes = frozenset(cuerpo.model_fields_set & {"asignado_a", "nota", "pospuesta_hasta"})
    if not presentes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No se mandó nada que anotar.",
        )
    try:
        fila = atencion.anotar(
            sesion,
            negocio,
            cuerpo.clave,
            atencion.Anotacion(
                asignado_a=cuerpo.asignado_a,
                nota=cuerpo.nota,
                pospuesta_hasta=cuerpo.pospuesta_hasta,
                campos=presentes,
            ),
            por=_quien_firma(operador_llave, quien_dice),
        )
    except atencion.ErrorDeAtencion as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return {"clave": cuerpo.clave, "atencion": fila.como_dict(fecha_emision_peru())}


@router.post("/negocios/{ruc}/pendientes/reintentar")
def reintentar_pendientes_del_negocio(ruc: str, alc: Operador, sesion: Sesion) -> dict:
    """El botón de la alerta "sin llegar a SUNAT": reintenta ahora.

    Pide ATENDER y no ADMINISTRAR: reenviar no cambia nada del negocio, solo
    termina de informar lo que ya emitió. Es justo lo que hace el operador
    que atiende la bandeja.
    """
    from app.tributacion import reintento

    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ATENDER)
    try:
        resultados = reintento.reintentar_pendientes(sesion, negocio, a_pedido=True)
    except reintento.ReintentoEnCurso as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    return reintento.informe(sesion, negocio, resultados)


class PlantillaDelTicket(BaseModel):
    """Lo que el negocio pone de su parte en el papel.

    Solo lo suyo. La denominacion, el RUC, el detalle, el IGV, el importe en
    letras, el valor resumen y el QR no estan aca y no se pueden apagar: sin
    ellos el papel deja de ser una representacion valida del comprobante.
    """

    model_config = ConfigDict(extra="forbid")

    ancho_mm: int = Field(default=80)
    logo: str | None = None
    cabecera: list[str] = Field(default_factory=list)
    pie: list[str] = Field(default_factory=list)


# La venta de la vista previa. Fija a proposito: lo que se esta revisando
# es el papel, no los numeros, y un total que cambia distrae.
MUESTRA_TOTAL = Decimal("46.00")
MUESTRA_SERIE = "B001"
MUESTRA_NUMERO = 148
MUESTRA_DOCUMENTO = "12345678"


def _muestra_del_papel(negocio: Negocio, jornada: date) -> dict:
    """Una venta de ejemplo con los numeros que de verdad saldrian.

    El desglose sale de la tasa REAL del negocio: un restaurante al 10,50% tiene
    que ver 10,50% en su papel. Una vista previa que miente sobre el IGV no
    sirve para revisar nada.

    Y el QR es un QR de verdad, armado con la misma funcion que el del
    ticket. Antes era un cuadro a cuadros dibujado con CSS, y eso ocultaba
    justo lo que hay que mirar: cuanto ocupa en un rollo de 58 mm.
    """
    gravado = money(MUESTRA_TOTAL / (UNO + factor_desde_porcentaje(negocio.tasa_igv)))
    igv = money(MUESTRA_TOTAL - gravado)

    # Un valor resumen inventado, y se dice que lo es. El QR se puede
    # escanear: sale texto, y SUNAT dira que ese comprobante no existe.
    # Es lo correcto — no hay ninguna venta detras.
    cadena = cadena_qr(
        ruc_emisor=negocio.ruc,
        tipo_comprobante=TipoComprobante.BOLETA.value,
        serie=MUESTRA_SERIE,
        numero=MUESTRA_NUMERO,
        total_igv=igv,
        importe_total=MUESTRA_TOTAL,
        fecha_emision=jornada,
        tipo_documento_cliente=TipoDocumentoIdentidad.DNI.value,
        numero_documento_cliente=MUESTRA_DOCUMENTO,
        valor_resumen="MUESTRA-SIN-VALOR",
    )
    return {
        "denominacion": "BOLETA DE VENTA ELECTRONICA",
        "comprobante": f"{MUESTRA_SERIE}-{MUESTRA_NUMERO:08d}",
        "fecha": jornada.isoformat(),
        "documento_cliente": MUESTRA_DOCUMENTO,
        "gravado": f"{gravado:.2f}",
        "igv": f"{igv:.2f}",
        "total": f"{MUESTRA_TOTAL:.2f}",
        "tasa_igv": f"{negocio.tasa_igv:.2f}",
        "letras": monto_en_letras(MUESTRA_TOTAL, Moneda.PEN),
        # Como imagen y no como SVG suelto: el motor de la consola pinta
        # atributos, no HTML crudo, y meterle una via para inyectar marcado
        # por un dato del servidor es abrir una puerta que no hace falta.
        "qr": "data:image/svg+xml;base64,"
        + base64.b64encode(qr_svg(cadena).encode("utf-8")).decode("ascii"),
        # Para que quede dicho en pantalla y nadie confunda la muestra con
        # un comprobante emitido.
        "aviso": "Venta de ejemplo. El QR no corresponde a ningun comprobante.",
    }


@router.get("/negocios/{ruc}/ticket")
def ver_plantilla(ruc: str, alc: Operador, sesion: Sesion) -> dict:
    """Como imprime hoy ese negocio. Si nunca configuro nada, la de fabrica."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    return {
        "ruc": negocio.ruc,
        "negocio": negocio.razon_social,
        "plantilla": ticket.plantilla_de(sesion, negocio).como_dict(),
        "anchos": list(ticket.ANCHOS),
        "columnas_por_ancho": ticket.COLUMNAS_POR_ANCHO,
        "muestra": _muestra_del_papel(negocio, fecha_emision_peru()),
    }


@router.put("/negocios/{ruc}/ticket")
def fijar_plantilla(
    ruc: str,
    cuerpo: PlantillaDelTicket,
    operador_llave: Operador,
    sesion: Sesion,
    quien_dice: Annotated[str | None, Header(alias="X-Operador")] = None,
) -> dict:
    """Personaliza el papel de ese negocio.

    Lo que no quepa en el ancho de rollo elegido se rechaza aca, que es
    cuando hay alguien mirando la pantalla y puede corregirlo. Descubrir que
    la despedida sale cortada con el local lleno no le sirve a nadie.
    """
    negocio = _negocio_en_alcance(sesion, ruc, operador_llave)
    _exigir(operador_llave, Permiso.ADMINISTRAR)
    try:
        guardada = ticket.guardar(
            sesion,
            negocio,
            ticket.Plantilla(
                ancho_mm=cuerpo.ancho_mm,
                logo=cuerpo.logo,
                cabecera=cuerpo.cabecera,
                pie=cuerpo.pie,
            ),
            por=_quien_firma(operador_llave, quien_dice),
        )
    except ticket.ErrorDePlantilla as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return {"ruc": negocio.ruc, "plantilla": guardada.como_dict()}


@router.delete("/negocios/{ruc}/ticket")
def restaurar_plantilla(ruc: str, alc: Operador, sesion: Sesion) -> dict:
    """Vuelve al ticket de fabrica."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ADMINISTRAR)
    return {"ruc": negocio.ruc, "plantilla": ticket.restaurar(sesion, negocio).como_dict()}


def _quien_firma(alc: Alcance, declarado: str | None) -> str | None:
    """Qué nombre queda en el registro.

    Con una cuenta, manda la cuenta: `X-Operador` es texto que el cliente
    declara, y un registro que anota lo que el cliente dice no es un
    registro. La cabecera solo vale entrando con la llave de emergencia,
    que no tiene persona detrás, y aun ahí queda marcada.
    """
    if alc.correo != "llave-de-administracion":
        return alc.correo
    if declarado and declarado.strip():
        return f"{declarado.strip()[:100]} (con llave)"
    return "llave-de-administracion"


ARCHIVOS = {
    # nombre en la ruta -> (carpeta, columna que guarda el nombre, qué es)
    "xml": ("xml", "xml_archivo", "el comprobante firmado"),
    "cdr": ("cdr", "cdr_archivo", "la constancia de SUNAT"),
}


@router.get("/negocios/{ruc}/historial/{serie}-{numero}")
def historial_del_comprobante(
    ruc: str, serie: str, numero: int, alc: Operador, sesion: Sesion, peticion: Request
) -> dict:
    """Cómo llegó un comprobante a su estado: cada cambio, con su hora y su motivo.

    Responde la pregunta que llega meses después: por qué esta boleta se
    informó tarde, o por qué este número tiene un rechazo. Es una lectura de
    los datos de un contribuyente, así que queda anotada como abrir su ficha.
    """
    from app.negocios.comprobantes import historial_de

    negocio = _negocio_en_alcance(sesion, ruc, alc)
    comprobante = buscar_comprobante(sesion, negocio, serie, numero)
    if comprobante is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{negocio.razon_social} no tiene el comprobante {serie}-{numero:08d}.",
        )
    anotar(sesion, negocio, Accion.VER_FICHA, origen=_origen(peticion))
    return {
        "comprobante": comprobante.numeracion,
        "estado": comprobante.estado,
        "historial": historial_de(sesion, comprobante),
    }


@router.get("/negocios/{ruc}/comprobantes/{serie}-{numero}/{cual}")
def descargar_archivo(
    ruc: str,
    serie: str,
    numero: int,
    cual: str,
    alc: Operador,
    sesion: Sesion,
    peticion: Request,
):
    """Baja el XML firmado o el CDR de un comprobante de ese negocio.

    El XML **es** el comprobante y el CDR es la prueba de que SUNAT lo
    recibió; hay obligación de conservarlos y de poder mostrarlos. Cuando un
    cliente llama porque perdió una factura, esto es lo que se le manda.

    Es una lectura de los datos de un contribuyente ajeno, así que queda
    anotada igual que abrir su ficha.
    """
    if cual not in ARCHIVOS:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No hay tal archivo.")
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    comprobante = buscar_comprobante(sesion, negocio, serie, numero)
    if comprobante is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{negocio.razon_social} no tiene el comprobante {serie}-{numero:08d}.",
        )

    from app.tributacion.almacen import carpeta as carpeta_de

    subcarpeta, columna, que_es = ARCHIVOS[cual]
    carpeta = carpeta_de(subcarpeta)
    nombre = getattr(comprobante, columna)
    if not nombre:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                f"De {comprobante.numeracion} no se guardó {que_es}. "
                "Suele pasar con los comprobantes que nunca llegaron a SUNAT."
            ),
        )

    # El nombre viene de la base, pero se compone acá contra la carpeta del
    # negocio: un nombre con `..` no puede sacar la lectura de su sitio.
    ruta = (Path(carpeta) / negocio.ruc / Path(nombre).name).resolve()
    raiz = Path(carpeta).resolve() / negocio.ruc
    if not str(ruta).startswith(str(raiz)) or not ruta.is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"El archivo de {comprobante.numeracion} ya no está en el disco.",
        )

    anotar(sesion, negocio, Accion.VER_FICHA, origen=_origen(peticion))
    return FileResponse(ruta, media_type="application/xml", filename=ruta.name)


@router.delete("/negocios/{ruc}/alertas/atencion/{clave:path}")
def olvidar_alerta(ruc: str, clave: str, alc: Operador, sesion: Sesion) -> dict:
    """Borra lo anotado y devuelve la alerta a la bandeja tal como estaba."""
    negocio = _negocio_en_alcance(sesion, ruc, alc)
    _exigir(alc, Permiso.ATENDER)
    return {"clave": clave, "borrado": atencion.olvidar(sesion, negocio, clave)}
