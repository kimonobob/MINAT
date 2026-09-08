"""La activación de una instalación: quién es el maestro, y que no lo sea otro.

El modelo es "cada negocio instala MINAT, pero tú mandas". El problema que
esto resuelve: si una instalación fresca dejara que cualquiera creara la
primera cuenta, el negocio que la instala se volvería **dueño de MINAT** -y
no lo es-. Tú eres el maestro; ellos reciben de ti una cuenta limitada.

La garantía es una **activación firmada**: una instalación sin cuentas está
bloqueada hasta que se pegue un código de activación, y ese código solo lo
puedes generar tú, porque va firmado con la clave privada de MINAT (la misma
familia que las licencias). El código crea TU cuenta maestra. Desde ahí tú
das de alta el negocio y creas las cuentas -limitadas- con las que ellos
entran. Reinstalar no los hace dueños: sin tu código, no hay maestro.

El código lleva el HASH de la contraseña, no la contraseña. Así, aunque
alguien vea el código, no saca tu clave: solo tú, que la elegiste al
generarlo, sabes con qué entrar.
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import licencia
from app.core.usuarios import Rol, Usuario, hay_usuarios

PREFIJO = "MINATACT1"


class ErrorDeActivacion(Exception):
    """El código de activación no es válido, o la instalación ya tiene dueño."""


@dataclass(frozen=True)
class CuentaMaestra:
    """La cuenta que crea un código de activación, ya verificada."""

    correo: str
    nombre: str
    contrasena_hash: str
    rol: str


def generar_token(correo: str, nombre: str, clave: str, rol: str | None = None) -> str:
    """Arma y firma un código de activación. Requiere la llave privada.

    Vive acá -y no solo en el script- para que el panel maestro pueda
    generarlo desde la consola. El código lleva el HASH de la clave, nunca
    la clave.
    """
    import json

    from app.core import firma
    from app.core.usuarios import cifrar_contrasena, revisar_contrasena

    revisar_contrasena(clave)
    carga = json.dumps(
        {
            "correo": correo.strip(),
            "nombre": (nombre or "Administrador").strip(),
            "hash": cifrar_contrasena(clave),
            "rol": rol or Rol.DUENO.value,
        },
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return f"{PREFIJO}.{base64.urlsafe_b64encode(carga).decode().rstrip('=')}.{firma.firmar(carga)}"


PREFIJO_NEGOCIO = "MINATNEG1"


def generar_negocio_token(
    negocio: dict,
    usuario: str,
    nombre: str,
    clave: str,
    certificado: dict | None = None,
    config: dict | None = None,
) -> str:
    """Firma el PAQUETE que deja lista la instalación de un local.

    Lleva todo lo que esa máquina necesita para funcionar sin que nadie
    configure nada a mano:

    - el **negocio** y la **cuenta** de su dueño (rol negocio, nunca de MINAT);
    - su **certificado digital** con la clave del .pfx, si se incluye;
    - la **configuración** del maestro que sí tiene sentido repartir -el token
      de consulta de RUC/DNI, de dónde bajar actualizaciones-.

    Va firmado: una instalación no aplica un paquete que no venga de MINAT.
    La contraseña del dueño viaja como HASH, nunca en claro.
    """
    import json

    from app.core import entorno, firma
    from app.core.usuarios import cifrar_contrasena, revisar_contrasena, revisar_correo

    revisar_contrasena(clave)
    cuerpo = {
        "negocio": negocio,
        "usuario": {
            "usuario": revisar_correo(usuario),
            "nombre": (nombre or "Dueño del negocio").strip(),
            "hash": cifrar_contrasena(clave),
        },
    }
    if certificado and certificado.get("pfx_b64"):
        cuerpo["certificado"] = {
            "pfx_b64": certificado["pfx_b64"],
            "clave": certificado.get("clave", ""),
        }
    if config:
        cuerpo["config"] = entorno.filtrar_lo_que_viaja(config)

    carga = json.dumps(cuerpo, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    firmado = firma.firmar(carga)
    return f"{PREFIJO_NEGOCIO}.{base64.urlsafe_b64encode(carga).decode().rstrip('=')}.{firmado}"


def crear_negocio_y_dueno(sesion: Session, token: str):
    """Crea el negocio y su cuenta de dueño a partir del código. Devuelve el usuario.

    Solo en una instalación SIN cuentas: es el arranque de un local. El dueño
    queda con rol NEGOCIO, atado a ese negocio; nunca es dueño de MINAT.
    """
    import json

    from app.core.usuarios import Rol, Usuario
    from app.negocios.modelos import Segmento
    from app.negocios.servicio import crear_negocio

    if hay_usuarios(sesion):
        raise ErrorDeActivacion("Esta instalación ya está configurada.")

    partes = (token or "").strip().split(".")
    if len(partes) != 3 or partes[0] != PREFIJO_NEGOCIO:
        raise ErrorDeActivacion("El código no tiene el formato de un código de negocio.")
    try:
        carga = licencia._b64d(partes[1])
    except (ValueError, base64.binascii.Error) as error:
        raise ErrorDeActivacion("El código está dañado.") from error
    if not licencia.verificar_firma(carga, partes[2]):
        raise ErrorDeActivacion("El código no está firmado por MINAT. No se aplica.")

    try:
        datos = json.loads(carga.decode("utf-8"))
        neg = datos["negocio"]
        usr = datos["usuario"]
    except (KeyError, ValueError) as error:
        raise ErrorDeActivacion("El código no trae los datos esperados.") from error

    try:
        seg = Segmento(neg.get("segmento", Segmento.RESTAURANTE.value))
    except ValueError:
        seg = Segmento.RESTAURANTE
    creado = crear_negocio(
        sesion,
        ruc=neg["ruc"],
        razon_social=neg["razon_social"],
        nombre_comercial=neg.get("nombre_comercial") or None,
        direccion=neg.get("direccion", "-"),
        ubigeo=neg.get("ubigeo", "000000"),
        departamento=neg.get("departamento", "-"),
        provincia=neg.get("provincia", "-"),
        distrito=neg.get("distrito", "-"),
        segmento=seg,
    )
    creado.negocio.interfaz = neg.get("interfaz") or "restaurante"

    # El certificado, si el paquete lo trae: se valida igual que en un alta
    # -que abra con esa clave y que sea de ESTE RUC- antes de guardarlo.
    cert = datos.get("certificado") or {}
    if cert.get("pfx_b64"):
        from app.negocios.alta import ErrorDeAlta, guardar_certificado, revisar_certificado

        try:
            revisado = revisar_certificado(cert["pfx_b64"], cert.get("clave", ""), neg["ruc"])
            ruta = guardar_certificado(revisado, neg["ruc"])
            creado.negocio.certificado_ruta = str(ruta)
            creado.negocio.certificado_password = cert.get("clave", "")
        except ErrorDeAlta as error:
            # Un certificado malo no puede tumbar el alta entera: el negocio
            # queda creado y el certificado se carga después desde la ficha.
            raise ErrorDeActivacion(
                f"El paquete trae un certificado que no se pudo instalar: {error}"
            ) from error

    sesion.commit()

    # La configuración que viajó (token de consulta, origen de actualizaciones).
    # Se filtra contra la lista blanca: un paquete no toca la llave maestra ni
    # la base de datos de quien lo recibe.
    config = datos.get("config")
    if config:
        from app.core import entorno

        entorno.guardar(entorno.filtrar_lo_que_viaja(config))

    dueno = Usuario(
        correo=usr["usuario"],
        nombre=str(usr.get("nombre", "Dueño del negocio"))[:120],
        contrasena_hash=usr["hash"],
        rol=Rol.NEGOCIO.value,
        negocio_id=creado.negocio.id,
    )
    sesion.add(dueno)
    sesion.commit()
    sesion.refresh(dueno)
    return dueno


def verificar_token(token: str) -> CuentaMaestra:
    """Abre el código y comprueba que lo firmó MINAT. Si no, falla."""
    partes = (token or "").strip().split(".")
    if len(partes) != 3 or partes[0] != PREFIJO:
        raise ErrorDeActivacion("El código de activación no tiene el formato esperado.")
    try:
        carga = licencia._b64d(partes[1])
    except (ValueError, base64.binascii.Error) as error:
        raise ErrorDeActivacion("El código de activación está dañado.") from error
    if not licencia.verificar_firma(carga, partes[2]):
        raise ErrorDeActivacion(
            "El código no está firmado por MINAT. Por seguridad no se activa."
        )
    try:
        datos = json.loads(carga.decode("utf-8"))
        return CuentaMaestra(
            correo=str(datos["correo"]),
            nombre=str(datos.get("nombre", "Administrador")),
            contrasena_hash=str(datos["hash"]),
            rol=str(datos.get("rol", Rol.DUENO.value)),
        )
    except (KeyError, ValueError) as error:
        raise ErrorDeActivacion("El código no trae los datos esperados.") from error


def crear_maestro(sesion: Session, token: str) -> Usuario:
    """Crea la cuenta maestra de esta instalación a partir del código.

    Solo funciona en una instalación SIN cuentas: es un arranque, no una
    puerta abierta. Una vez que hay maestro, las demás cuentas se crean
    desde adentro, con sesión.
    """
    if hay_usuarios(sesion):
        raise ErrorDeActivacion("Esta instalación ya está activada.")
    cuenta = verificar_token(token)
    if sesion.scalar(select(Usuario).where(Usuario.correo == cuenta.correo)):
        raise ErrorDeActivacion(f"Ya existe una cuenta con el correo {cuenta.correo}.")
    usuario = Usuario(
        correo=cuenta.correo,
        nombre=cuenta.nombre[:120],
        contrasena_hash=cuenta.contrasena_hash,
        rol=cuenta.rol,
    )
    sesion.add(usuario)
    sesion.commit()
    sesion.refresh(usuario)
    return usuario


__all__ = ["CuentaMaestra", "ErrorDeActivacion", "crear_maestro", "verificar_token"]
