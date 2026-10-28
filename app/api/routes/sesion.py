"""Entrar, salir y saber quién eres.

La cookie es el único sitio donde vive la sesión en el navegador, y va con
tres cerrojos:

- `HttpOnly`: el JavaScript de la página no la puede leer. Lo que había
  antes —un token en `localStorage`— se lo lleva cualquier script que
  llegue a entrar.
- `SameSite=Strict`: no viaja cuando la petición sale de otra página. Es lo
  que corta de raíz que un sitio ajeno haga acciones con tu sesión.
- `Secure` fuera de desarrollo: no sale si la conexión no es HTTPS.

Y una regla del oficio: **no existe un endpoint para crear la primera
cuenta**. Eso se hace desde el servidor con `python -m scripts.crear_usuario`.
Un «registro abierto hasta que exista el primer usuario» es una puerta que
alguien encuentra antes que tú.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, Header, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencias import Sesion
from app.core import usuarios
from app.core.config import settings
from app.core.red import es_este_equipo
from app.core.usuarios import ErrorDeUsuario, FaltaSegundoFactor, Permiso, Rol, Usuario

router = APIRouter(prefix="/sesion", tags=["sesion"])

COOKIE = "minat_sesion"


def _origen(peticion: Request) -> str:
    return peticion.client.host if peticion.client else "?"


# --- de quién es la petición ----------------------------------------------


def usuario_actual(
    sesion: Sesion,
    minat_sesion: Annotated[str | None, Cookie(alias=COOKIE)] = None,
) -> Usuario:
    """El usuario de la cookie, o corta la petición."""
    usuario = usuarios.usuario_de_sesion(sesion, minat_sesion)
    if usuario is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Tu sesión no está abierta o ya venció. Vuelve a entrar.",
        )
    return usuario


UsuarioActual = Annotated[Usuario, Depends(usuario_actual)]


def exige(permiso: Permiso):
    """Dependencia que pide un permiso concreto.

    Se pide por la ACCIÓN y no por el cargo: `exige(Permiso.ADMINISTRAR)` se
    lee solo, y el día que haya un rol nuevo no hay que revisar cada ruta
    para ver a quién había que agregar.
    """

    def guardian(usuario: UsuarioActual) -> Usuario:
        if not usuario.puede(permiso):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=(
                    f"Tu cuenta es de {usuario.papel.etiqueta.lower()} y esto necesita "
                    f"permiso de «{permiso.value}». Pídeselo al dueño."
                ),
            )
        return usuario

    return guardian


# --- entrar y salir --------------------------------------------------------


class Credenciales(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correo: str = Field(min_length=3, max_length=160)
    contrasena: str = Field(min_length=1, max_length=200)
    # Solo lo piden las cuentas con segundo factor. Mandarlo de más no daña.
    codigo: str | None = Field(default=None, max_length=12)


def cookie_segura(peticion: Request) -> bool:
    """Si la cookie de sesión lleva Secure (solo viaja por HTTPS).

    En desarrollo no: se entra por http://127.0.0.1. Fuera de desarrollo sí,
    con una excepción: la ventana de la app de escritorio, que entra por
    HTTP a 127.0.0.1 y nunca sale de la máquina. Desde otro equipo solo se
    llega por HTTPS (main.py rechaza lo demás), y detrás de un proxy
    declarado el usuario siempre viene por HTTPS.
    """
    if settings.es_desarrollo:
        return False
    if peticion.url.scheme == "https" or settings.APP_PROXY:
        return True
    return not es_este_equipo(peticion.client.host if peticion.client else None)


def _poner_cookie(respuesta: Response, token: str, peticion: Request) -> None:
    respuesta.set_cookie(
        COOKIE,
        token,
        httponly=True,
        samesite="strict",
        secure=cookie_segura(peticion),
        max_age=usuarios.HORAS_INACTIVIDAD * 3600,
        path="/",
    )


@router.get("/estado")
def estado(sesion: Sesion) -> dict:
    """¿Esta instalación ya tiene un maestro, o está sin activar?

    Lo usa la pantalla de entrada para saber qué mostrar: el login normal, o
    la activación (cuando la instalación está recién puesta y sin cuentas).
    No revela nada sensible: solo si hay o no una cuenta todavía.
    """
    return {"activada": usuarios.hay_usuarios(sesion)}


class CodigoDeActivacion(BaseModel):
    """El código firmado que activa la instalación y crea la cuenta maestra."""

    model_config = ConfigDict(extra="forbid")

    token: str = Field(min_length=1)


@router.post("/activar")
def activar(datos: CodigoDeActivacion, sesion: Sesion) -> dict:
    """Activa una instalación fresca creando la cuenta maestra desde el código.

    Esto NO es un registro abierto -la regla del oficio que este archivo
    respeta-: solo funciona si no hay ninguna cuenta, y solo con un código
    firmado con la clave privada de MINAT. Un negocio no puede fabricarlo,
    así que no puede hacerse dueño de MINAT ni reinstalando. Ver
    `app/core/activacion.py`.
    """
    from app.core import activacion

    token = (datos.token or "").strip()
    try:
        # Dos tipos de código: el de negocio (crea el dueño del negocio, lo
        # normal) y el maestro (crea el dueño de MINAT, solo tu máquina).
        if token.startswith(activacion.PREFIJO_NEGOCIO):
            cuenta = activacion.crear_negocio_y_dueno(sesion, token)
        else:
            cuenta = activacion.crear_maestro(sesion, token)
    except activacion.ErrorDeActivacion as error:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(error)) from error
    return {"activada": True, "correo": cuenta.correo}


@router.post("")
def entrar(
    credenciales: Credenciales,
    respuesta: Response,
    sesion: Sesion,
    peticion: Request,
    user_agent: Annotated[str | None, Header()] = None,
) -> dict:
    """Abre la sesión y deja la cookie puesta."""
    try:
        usuario, token = usuarios.ingresar(
            sesion,
            credenciales.correo,
            credenciales.contrasena,
            codigo=credenciales.codigo,
            origen=_origen(peticion),
            agente=user_agent,
        )
    except FaltaSegundoFactor as error:
        # La contraseña estuvo bien: se pide el código, con una marca que la
        # pantalla entiende. Solo después de la contraseña correcta — antes
        # delataría qué cuentas tienen 2FA.
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"falta_codigo": True, "mensaje": str(error)},
        ) from error
    except ErrorDeUsuario as error:
        # 401 y no 422: es una credencial rechazada, no un cuerpo mal armado.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(error)) from error

    _poner_cookie(respuesta, token, peticion)
    return {"usuario": usuario.como_dict()}


@router.delete("")
def salir(
    respuesta: Response,
    sesion: Sesion,
    minat_sesion: Annotated[str | None, Cookie(alias=COOKIE)] = None,
) -> dict:
    """Cierra esta sesión. La de los demás equipos sigue abierta."""
    cerrada = usuarios.cerrar(sesion, minat_sesion)
    respuesta.delete_cookie(COOKIE, path="/")
    return {"cerrada": cerrada}


@router.get("/yo")
def yo(usuario: UsuarioActual) -> dict:
    """Quién soy y hasta dónde llego. Lo pide la consola al abrirse."""
    return {"usuario": usuario.como_dict()}


class CambioDeContrasena(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actual: str = Field(min_length=1, max_length=200)
    nueva: str = Field(min_length=1, max_length=200)


@router.post("/contrasena")
def cambiar_contrasena(
    cuerpo: CambioDeContrasena,
    usuario: UsuarioActual,
    respuesta: Response,
    sesion: Sesion,
    peticion: Request,
    user_agent: Annotated[str | None, Header()] = None,
) -> dict:
    """Cambia la propia contraseña. Pide la actual aunque ya estés dentro.

    Sin eso, una pantalla desatendida un minuto es una cuenta perdida para
    siempre: cualquiera que pase le pone otra contraseña.
    """
    if not usuarios.verificar_contrasena(cuerpo.actual, usuario.contrasena_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="La contraseña actual no es esa."
        )
    try:
        usuarios.cambiar_contrasena(sesion, usuario, cuerpo.nueva)
    except ErrorDeUsuario as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error

    # Cambiarla cierra todas las sesiones, incluida esta. Se abre una nueva
    # para no echar de la pantalla a quien acaba de hacer lo correcto.
    _, token = usuarios.ingresar(
        sesion,
        usuario.correo,
        cuerpo.nueva,
        origen=_origen(peticion),
        agente=user_agent,
    )
    _poner_cookie(respuesta, token, peticion)
    return {"cambiada": True}


# --- el segundo factor -----------------------------------------------------


class ConContrasena(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contrasena: str = Field(min_length=1, max_length=200)


class ConCodigo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    codigo: str = Field(min_length=6, max_length=12)


class QuitarDosPasos(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contrasena: str = Field(min_length=1, max_length=200)
    codigo: str = Field(min_length=6, max_length=12)


def _exigir_contrasena(usuario: Usuario, contrasena: str) -> None:
    """Tocar el segundo factor pide la contraseña aunque haya sesión.

    Sin esto, una pantalla desatendida un minuto alcanza para que alguien
    enrole SU teléfono — y el dueño legítimo no puede volver a entrar.
    """
    if not usuarios.verificar_contrasena(contrasena, usuario.contrasena_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="La contraseña no es esa."
        )


@router.post("/dos-pasos")
def preparar_dos_pasos(cuerpo: ConContrasena, usuario: UsuarioActual, sesion: Sesion) -> dict:
    """Genera el secreto y devuelve el QR. Todavía no protege nada.

    Se activa recién al confirmar con un código válido: así no existe el
    estado en el que la cuenta exige un código que ningún aparato tiene.
    """
    _exigir_contrasena(usuario, cuerpo.contrasena)
    alta = usuarios.iniciar_dos_pasos(sesion, usuario)
    return {
        "qr": alta.qr_svg_data,
        # En texto también: hay quien mira la consola EN el teléfono y no
        # puede escanearse a sí mismo. Lo escribe a mano en la aplicación.
        "secreto": alta.secreto,
        "emisor": "MINAT",
    }


@router.post("/dos-pasos/confirmar")
def confirmar_dos_pasos(cuerpo: ConCodigo, usuario: UsuarioActual, sesion: Sesion) -> dict:
    try:
        usuarios.confirmar_dos_pasos(sesion, usuario, cuerpo.codigo)
    except ErrorDeUsuario as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return {"activado": True, "usuario": usuario.como_dict()}


@router.post("/dos-pasos/quitar")
def quitar_dos_pasos(cuerpo: QuitarDosPasos, usuario: UsuarioActual, sesion: Sesion) -> dict:
    """Apagarlo pide contraseña Y un código vigente: es bajar una defensa.

    Si el teléfono se perdió, esto no sirve a propósito — para eso está
    `python -m scripts.quitar_dos_pasos` en el servidor, que exige lo que
    un atacante remoto no tiene: estar dentro de la máquina.
    """
    _exigir_contrasena(usuario, cuerpo.contrasena)
    if not usuario.totp_activo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Esta cuenta no tiene el segundo factor activo.",
        )
    from app.core import dos_pasos as topt
    from app.core import secretos as secretos_

    secreto = secretos_.descifrar(usuario.totp_secreto)
    if topt.verificar(secreto, cuerpo.codigo, ultimo_paso_usado=usuario.totp_paso or 0) is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Ese código no vale.")
    usuarios.quitar_dos_pasos(sesion, usuario)
    return {"activado": False}


# --- las cuentas, para el dueño -------------------------------------------


class CuentaNueva(BaseModel):
    model_config = ConfigDict(extra="forbid")

    correo: str = Field(min_length=3, max_length=160)
    nombre: str = Field(min_length=2, max_length=120)
    # Si viene vacía, MINAT genera una fuerte y la devuelve una vez. Así
    # quien crea la cuenta no tiene que inventar una débil.
    contrasena: str | None = Field(default=None, max_length=200)
    rol: Rol = Rol.OPERADOR
    # Solo para las cuentas de negocio, y opcional: se puede crear sin
    # negocio y asignárselo después ("por regularizar"). Se manda el RUC,
    # que es lo que el dueño de MINAT tiene a la vista, no un id interno.
    negocio_ruc: str | None = Field(default=None, max_length=11)


@router.get("/usuarios")
def listar(_: Annotated[Usuario, Depends(exige(Permiso.USUARIOS))], sesion: Sesion) -> dict:
    from sqlalchemy import select

    from app.negocios.modelos import Negocio

    filas = sesion.scalars(select(Usuario).order_by(Usuario.creado_en)).all()
    rucs = {n.id: n.ruc for n in sesion.scalars(select(Negocio)).all()}
    cuentas = []
    for u in filas:
        d = u.como_dict()
        d["negocio_ruc"] = rucs.get(u.negocio_id)
        cuentas.append(d)
    negocios = [
        {"ruc": n.ruc, "nombre": n.razon_social}
        for n in sesion.scalars(select(Negocio).order_by(Negocio.razon_social)).all()
    ]
    return {
        "cantidad": len(cuentas),
        "usuarios": cuentas,
        "roles": [{"valor": r.value, "etiqueta": r.etiqueta} for r in Rol],
        # Para el selector "cuenta de qué negocio" al crear una de negocio.
        "negocios": negocios,
    }


@router.post("/usuarios", status_code=status.HTTP_201_CREATED)
def crear(
    cuerpo: CuentaNueva,
    quien: Annotated[Usuario, Depends(exige(Permiso.USUARIOS))],
    sesion: Sesion,
) -> dict:
    # El negocio es opcional al crear: una cuenta de negocio puede nacer sin
    # él y regularizarse después. Si se manda un RUC, tiene que existir.
    negocio_id = None
    if cuerpo.negocio_ruc:
        from sqlalchemy import select

        from app.negocios.modelos import Negocio

        negocio = sesion.scalar(select(Negocio).where(Negocio.ruc == cuerpo.negocio_ruc))
        if negocio is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"No hay ningún negocio con RUC {cuerpo.negocio_ruc}.",
            )
        negocio_id = negocio.id

    # Sin contraseña, MINAT la genera y la devuelve una sola vez para que el
    # dueño de MINAT se la entregue a la persona; ella la cambia al entrar.
    generada = None
    contrasena = cuerpo.contrasena
    if not contrasena:
        contrasena = generada = usuarios.generar_contrasena()

    try:
        nuevo = usuarios.crear_usuario(
            sesion,
            correo=cuerpo.correo,
            nombre=cuerpo.nombre,
            contrasena=contrasena,
            rol=cuerpo.rol,
            negocio_id=negocio_id,
        )
    except ErrorDeUsuario as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return {
        "usuario": nuevo.como_dict(),
        "creada_por": quien.correo,
        # Solo si la generó MINAT. Se muestra una vez: no se vuelve a poder ver.
        "contrasena_generada": generada,
    }


class AsignarNegocio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    negocio_ruc: str = Field(min_length=11, max_length=11)


@router.post("/usuarios/{usuario_id}/negocio")
def asignar_negocio(
    usuario_id: int,
    cuerpo: AsignarNegocio,
    _: Annotated[Usuario, Depends(exige(Permiso.USUARIOS))],
    sesion: Sesion,
) -> dict:
    """Regulariza una cuenta de negocio: le asigna el negocio que le faltaba."""
    from sqlalchemy import select

    from app.negocios.modelos import Negocio

    objetivo = sesion.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No existe esa cuenta.")
    negocio = sesion.scalar(select(Negocio).where(Negocio.ruc == cuerpo.negocio_ruc))
    if negocio is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"No hay ningún negocio con RUC {cuerpo.negocio_ruc}.",
        )
    try:
        usuarios.asignar_negocio(sesion, objetivo, negocio.id)
    except ErrorDeUsuario as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    return {"usuario": objetivo.como_dict()}


@router.post("/usuarios/{usuario_id}/desactivar")
def desactivar(
    usuario_id: int,
    quien: Annotated[Usuario, Depends(exige(Permiso.USUARIOS))],
    sesion: Sesion,
) -> dict:
    """Le quita el acceso a alguien, y le cierra las sesiones abiertas.

    Desactivar sin cerrar sesiones no sirve de nada: quien ya estaba dentro
    se queda dentro hasta que caduque, que puede ser mañana.
    """
    if usuario_id == quien.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No puedes desactivar tu propia cuenta: te quedarías fuera.",
        )
    objetivo = sesion.get(Usuario, usuario_id)
    if objetivo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No existe esa cuenta.")

    objetivo.activo = False
    cerradas = usuarios.cerrar_todas(sesion, objetivo)
    sesion.commit()
    return {"usuario": objetivo.como_dict(), "sesiones_cerradas": cerradas}


__all__ = ["UsuarioActual", "exige", "router", "usuario_actual"]
