"""Quién entra a MINAT, con qué contraseña y hasta dónde llega.

Hasta acá la consola estaba detrás de **una sola llave compartida**. Servía
mientras el operador era una persona; deja de servir en cuanto hay dos,
porque una llave compartida no se puede quitar a nadie sin quitársela a
todos, y el registro de accesos no puede decir quién miró qué.

Y lo que hay detrás de esa puerta no es un panel cualquiera: son los
certificados digitales de veinte contribuyentes. Quien tenga uno puede
emitir a nombre de ese RUC.

Cuatro decisiones que definen la seguridad de esto:

1. **La contraseña nunca se guarda.** Se guarda un `scrypt` con sal propia.
   Es de la biblioteca estándar a propósito: no añade dependencias, corre
   en cualquier host y es *memoria dura* — encarece el ataque por fuerza
   bruta con hardware dedicado, que es de lo que hay que defenderse.

   El hash guarda **sus propios parámetros**, así que subir el coste el año
   que viene no invalida las contraseñas de nadie: se recalculan solas la
   próxima vez que cada quien entre.

2. **La sesión vive en el servidor.** La cookie solo lleva un identificador
   al azar, y en la base queda su huella, nunca el valor. Así una sesión se
   puede cortar de verdad —desde acá— en vez de esperar a que caduque sola
   en el navegador de alguien que ya no trabaja contigo.

3. **La cookie no la puede leer el JavaScript** (`HttpOnly`) ni viaja a
   otro sitio (`SameSite=Strict`). El token en `localStorage` que había
   antes se lo lleva cualquier script que entre a la página.

4. **Los intentos fallidos cuestan.** Tras varios seguidos, la cuenta queda
   trabada un rato. Sin eso, una contraseña de ocho letras se prueba entera
   en una tarde.

Las llaves de los negocios NO son esto y no se tocan. Esas son de máquina a
máquina —una caja emitiendo— y no tienen persona detrás. Cajas con llave,
personas con cuenta; mezclarlo es donde se rompen estos sistemas.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta
from enum import Enum

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core import dos_pasos, secretos
from app.core.database import Base
from app.core.registro import obtener
from app.tributacion.domain.tiempo import ahora_peru_naive

registro = obtener("usuarios")

# --- coste del hash --------------------------------------------------------
#
# n=2^15 con r=8 pide unos 32 MB por intento. En un servidor no se nota —una
# entrada por persona y por día— y a quien pruebe contraseñas en masa le
# cuesta memoria, que es lo caro de conseguir en paralelo.
#
# Estos números se pueden subir: quedan escritos dentro de cada hash.
SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SAL_BYTES = 16
LARGO_CLAVE = 32

MINIMO_CONTRASENA = 10

# Cuánto dura una sesión sin actividad, y cuánto como máximo pase lo que
# pase. Un panel con datos tributarios ajenos no se queda abierto de noche.
HORAS_INACTIVIDAD = 8
DIAS_MAXIMO = 7

INTENTOS_ANTES_DE_TRABAR = 5
MINUTOS_TRABADA = 15

_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Nombre de usuario: letras, dígitos, punto, guion y guion bajo; 3+ caracteres.
_USUARIO = re.compile(r"^[a-z0-9._-]{3,}$")


class ErrorDeUsuario(Exception):
    """Algo de la cuenta no cuadra y hay que corregirlo."""


class FaltaSegundoFactor(ErrorDeUsuario):
    """La contraseña estuvo bien y ahora toca el código del teléfono.

    Es una excepción propia para que la pantalla sepa QUÉ pedir. Y solo se
    levanta después de la contraseña correcta: preguntada antes, delataría
    qué cuentas tienen 2FA — información que a un atacante le ordena la
    lista de a quién atacar primero.
    """


class Rol(str, Enum):
    """Hasta dónde llega cada quien.

    Hay dos mundos, y la diferencia es de quién dependen las cuentas:

    - Los del lado de MINAT (dueño, operador, contador). Ven TODA la cartera.
      Son tú y quien te ayude a atender a los negocios.
    - El dueño de un negocio (`negocio`). Ve SOLO el suyo: entra a su cuenta,
      configura su certificado y su ticket, saca el enlace de su caja, pero
      no crea negocios ni ve los de nadie más. Va siempre con un `negocio_id`.
    """

    DUENO = "dueno"
    OPERADOR = "operador"
    CONTADOR = "contador"
    NEGOCIO = "negocio"

    @property
    def etiqueta(self) -> str:
        return {
            Rol.DUENO: "Dueño de MINAT",
            Rol.OPERADOR: "Operador",
            Rol.CONTADOR: "Contador",
            Rol.NEGOCIO: "Dueño del negocio",
        }[self]

    @property
    def es_de_negocio(self) -> bool:
        """Si la cuenta está atada a un solo negocio (y no ve los demás)."""
        return self is Rol.NEGOCIO


class Permiso(str, Enum):
    """Lo que se puede hacer, dicho por la acción y no por el cargo."""

    VER = "ver"
    ATENDER = "atender"
    ADMINISTRAR = "administrar"  # configurar UN negocio: certificado, tasa, ticket, llave
    CARTERA = "cartera"  # dar de alta negocios nuevos
    USUARIOS = "usuarios"  # crear cuentas


# Quién puede qué. El contador entra a mirar y nada más; el operador atiende
# la bandeja; el dueño de MINAT hace todo, incluido crear negocios y cuentas.
# El dueño de un negocio administra el suyo -su certificado, su ticket, sus
# alertas- pero no tiene CARTERA (no crea negocios) ni USUARIOS (no crea
# cuentas): eso lo hace MINAT.
# Ver toda la cartera NO es un permiso: lo da tener `negocio_id` en nulo
# (ser de MINAT). Por eso el operador y el contador ven todos los negocios
# aunque no tengan CARTERA. CARTERA es solo dar de alta negocios nuevos, y
# la reserva el dueño de MINAT.
PERMISOS = {
    Rol.DUENO: frozenset(Permiso),
    Rol.OPERADOR: frozenset({Permiso.VER, Permiso.ATENDER}),
    Rol.CONTADOR: frozenset({Permiso.VER}),
    # El dueño del negocio administra el suyo: sin CARTERA (no crea negocios)
    # ni USUARIOS (no crea cuentas). Su alcance a UN negocio lo pone
    # `negocio_id`, no el rol.
    Rol.NEGOCIO: frozenset({Permiso.VER, Permiso.ATENDER, Permiso.ADMINISTRAR}),
}


class Usuario(Base):
    """Una persona con acceso a la consola."""

    __tablename__ = "usuarios"

    id: Mapped[int] = mapped_column(primary_key=True)
    correo: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    nombre: Mapped[str] = mapped_column(String(120))
    contrasena_hash: Mapped[str] = mapped_column(String(255))
    rol: Mapped[str] = mapped_column(String(20), default=Rol.OPERADOR.value)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)

    # A qué negocio pertenece la cuenta. Nulo = es de MINAT y ve toda la
    # cartera. Con un negocio = es el dueño de ESE negocio y solo ve el suyo.
    # Es lo que separa "tú, que atiendes a todos" de "tu cliente, que entra
    # a lo suyo".
    negocio_id: Mapped[int | None] = mapped_column(
        ForeignKey("negocios.id"), default=None, index=True
    )

    # El segundo factor. El secreto va cifrado con la llave maestra, como
    # las contraseñas de los certificados: la base sola no genera códigos.
    # `totp_paso` guarda el paso del último código aceptado — es lo que
    # impide que el mismo código entre dos veces.
    totp_secreto: Mapped[str | None] = mapped_column(String(200), default=None)
    totp_activo: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_paso: Mapped[int] = mapped_column(Integer, default=0)

    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    ultimo_ingreso: Mapped[datetime | None] = mapped_column(DateTime, default=None)
    intentos_fallidos: Mapped[int] = mapped_column(Integer, default=0)
    trabada_hasta: Mapped[datetime | None] = mapped_column(DateTime, default=None)

    @property
    def papel(self) -> Rol:
        try:
            return Rol(self.rol)
        except ValueError:
            # Un rol que no existe se trata como el más restringido. Nunca
            # al revés: un dato corrupto no puede ascender a nadie.
            registro.warning("Rol desconocido %r en el usuario %s", self.rol, self.correo)
            return Rol.CONTADOR

    def puede(self, permiso: Permiso) -> bool:
        return self.activo and permiso in PERMISOS[self.papel]

    @property
    def por_regularizar(self) -> bool:
        """Cuenta de negocio a la que aún no se le asignó su negocio."""
        return self.papel.es_de_negocio and self.negocio_id is None

    @property
    def debe_activar_2fa(self) -> bool:
        """Solo las cuentas de MINAT que administran, y solo en producción.

        Al local no se le exige: MINAT corre en su PC, en su red, y contra esa
        amenaza bastan contraseña fuerte y bloqueo por intentos. Forzar un
        código del teléfono a una cajera solo generaba papelitos con el
        secreto pegados a la pantalla.

        Quien administra desde MINAT es otra cosa: esa cuenta ve certificados
        y Claves SOL de los negocios, y una contraseña filtrada no debería
        alcanzar para llevárselos (auditoría, AUD-07). En beta y desarrollo no
        se exige, para no frenar las pruebas.
        """
        from app.core.config import settings

        return (
            settings.en_produccion
            and not self.totp_activo
            and not self.papel.es_de_negocio
            and self.puede(Permiso.ADMINISTRAR)
        )

    def esta_trabada(self, ahora: datetime | None = None) -> bool:
        if self.trabada_hasta is None:
            return False
        return (ahora or ahora_peru_naive()) < self.trabada_hasta

    def como_dict(self) -> dict:
        return {
            "id": self.id,
            "correo": self.correo,
            "nombre": self.nombre,
            "rol": self.rol,
            "rol_etiqueta": self.papel.etiqueta,
            "activo": self.activo,
            "permisos": sorted(p.value for p in PERMISOS[self.papel]),
            "dos_pasos": bool(self.totp_activo),
            # El negocio al que está atada, si es cuenta de negocio. La
            # consola lo usa para saber si mostrar toda la cartera o solo
            # el suyo. `negocio_ruc` lo rellena quien arma el dict.
            "negocio_id": self.negocio_id,
            "de_negocio": self.papel.es_de_negocio,
            "por_regularizar": self.por_regularizar,
            "debe_activar_2fa": self.debe_activar_2fa,
            "ultimo_ingreso": self.ultimo_ingreso.isoformat() if self.ultimo_ingreso else None,
        }


class SesionAbierta(Base):
    """Una sesión viva. En la base queda la huella del token, nunca el token.

    Igual que las llaves de los negocios: si alguien se lleva una copia de
    la base, no se lleva con ella la forma de entrar.
    """

    __tablename__ = "sesiones"

    id: Mapped[int] = mapped_column(primary_key=True)
    huella: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    usuario_id: Mapped[int] = mapped_column(ForeignKey("usuarios.id"), index=True)

    creada_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    vista_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    expira_en: Mapped[datetime] = mapped_column(DateTime)
    origen: Mapped[str | None] = mapped_column(String(60), default=None)
    agente: Mapped[str | None] = mapped_column(String(200), default=None)


# --- contraseñas -----------------------------------------------------------


def cifrar_contrasena(contrasena: str) -> str:
    """`scrypt$n$r$p$sal$clave`, con los parámetros dentro.

    Guardarlos permite subir el coste más adelante y que las contraseñas
    viejas se sigan pudiendo comprobar — se recalculan al siguiente ingreso.
    """
    sal = secrets.token_bytes(SAL_BYTES)
    clave = _derivar(contrasena, sal, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(sal)}${_b64(clave)}"


def verificar_contrasena(contrasena: str, guardado: str) -> bool:
    """Compara en tiempo constante. Nunca dice *dónde* falló."""
    try:
        etiqueta, n, r, p, sal, clave = guardado.split("$")
        if etiqueta != "scrypt":
            return False
        esperada = base64.b64decode(clave)
        calculada = _derivar(contrasena, base64.b64decode(sal), int(n), int(r), int(p))
    except (ValueError, TypeError):
        registro.warning("Hash de contraseña ilegible")
        return False
    return hmac.compare_digest(esperada, calculada)


def hay_que_recifrar(guardado: str) -> bool:
    """Si el hash se hizo con parámetros más flojos que los de hoy."""
    try:
        etiqueta, n, r, p, _, _ = guardado.split("$")
        return etiqueta != "scrypt" or (int(n), int(r), int(p)) != (SCRYPT_N, SCRYPT_R, SCRYPT_P)
    except ValueError:
        return True


def _derivar(contrasena: str, sal: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        contrasena.encode("utf-8"), salt=sal, n=n, r=r, p=p, dklen=LARGO_CLAVE, maxmem=2**26
    )


def _b64(crudo: bytes) -> str:
    return base64.b64encode(crudo).decode("ascii")


def revisar_contrasena(contrasena: str) -> str:
    """Lo mínimo, y dicho en claro.

    Se pide largo y no un zoo de símbolos: «Contraseña1!» cumple cualquier
    regla de mayúsculas y números y se rompe en segundos; una frase de
    cuatro palabras no.
    """
    if len(contrasena or "") < MINIMO_CONTRASENA:
        raise ErrorDeUsuario(
            f"La contraseña necesita al menos {MINIMO_CONTRASENA} caracteres. "
            "Una frase de tres o cuatro palabras es más segura y más fácil de recordar."
        )
    return contrasena


def generar_contrasena() -> str:
    """Una contraseña de caracteres aleatorios, para entregar y que se cambie.

    Sin palabras con sentido: 20 caracteres al azar entre mayúsculas,
    minúsculas, dígitos y símbolos. No se dicta por teléfono -se copia y se
    pega- pero no hay diccionario que la adivine. La genera MINAT para que
    quien crea la cuenta no tenga que inventar una débil ni pensarla.

    Garantiza al menos uno de cada clase, así que siempre supera cualquier
    regla de "mayúscula, minúscula, número y símbolo".
    """
    largo = 20
    minus = "abcdefghijkmnopqrstuvwxyz"  # sin 'l', que se confunde con '1'
    mayus = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # sin 'I' ni 'O'
    digitos = "23456789"  # sin '0' ni '1'
    simbolos = "!@#$%*+-=?"
    todos = minus + mayus + digitos + simbolos
    # Uno de cada clase asegurado; el resto, libre.
    obligatorios = [
        secrets.choice(minus),
        secrets.choice(mayus),
        secrets.choice(digitos),
        secrets.choice(simbolos),
    ]
    resto = [secrets.choice(todos) for _ in range(largo - len(obligatorios))]
    clave = obligatorios + resto
    # Barajar para que las clases obligatorias no queden siempre al inicio.
    secrets.SystemRandom().shuffle(clave)
    return "".join(clave)


def asignar_negocio(sesion: Session, usuario: Usuario, negocio_id: int) -> None:
    """Regulariza una cuenta de negocio: le asigna el negocio que le faltaba.

    Solo tiene sentido en cuentas de negocio. Una de MINAT no se ata a
    ninguno, así que pedirlo es un error de quien lo intenta.
    """
    if not usuario.papel.es_de_negocio:
        raise ErrorDeUsuario("Solo una cuenta de negocio se asocia a un negocio.")
    usuario.negocio_id = negocio_id
    sesion.commit()
    registro.info("Cuenta %s asignada al negocio %s", usuario.correo, negocio_id)


def revisar_correo(correo: str) -> str:
    """Valida el identificador de acceso: un correo O un nombre de usuario.

    Antes solo se aceptaba un correo. Ahora el maestro crea cuentas con un
    usuario (ej. "cuatrodragones"), así que también vale un nombre simple:
    letras, dígitos, punto, guion y guion bajo, de 3 caracteres o más. Un
    correo sigue siendo válido -es un identificador más-.
    """
    limpio = (correo or "").strip().lower()
    if _CORREO.match(limpio):
        return limpio
    if _USUARIO.match(limpio):
        return limpio
    raise ErrorDeUsuario(
        f"'{correo}' no vale como usuario. Usa letras y números (mínimo 3), o un correo."
    )


# --- cuentas ---------------------------------------------------------------


def crear_usuario(
    sesion: Session,
    *,
    correo: str,
    nombre: str,
    contrasena: str,
    rol: Rol = Rol.OPERADOR,
    negocio_id: int | None = None,
) -> Usuario:
    limpio = revisar_correo(correo)
    revisar_contrasena(contrasena)
    if not (nombre or "").strip():
        raise ErrorDeUsuario("Falta el nombre de la persona.")

    # Una cuenta de negocio PUEDE nacer sin negocio: se crea primero y se le
    # asigna después ("por regularizar"). Mientras no lo tenga, entra pero no
    # ve ningún negocio. Lo que sí es un error es atar una cuenta de MINAT a
    # un negocio: se saltaría su propio alcance de ver toda la cartera.
    if not rol.es_de_negocio and negocio_id is not None:
        raise ErrorDeUsuario("Una cuenta de MINAT no se ata a un negocio: ve toda la cartera.")

    if sesion.scalar(select(Usuario).where(Usuario.correo == limpio)) is not None:
        raise ErrorDeUsuario(f"Ya hay una cuenta con el correo {limpio}.")

    usuario = Usuario(
        correo=limpio,
        nombre=nombre.strip()[:120],
        contrasena_hash=cifrar_contrasena(contrasena),
        rol=rol.value,
        negocio_id=negocio_id,
    )
    sesion.add(usuario)
    sesion.commit()
    sesion.refresh(usuario)
    registro.info("Cuenta creada: %s (%s)", limpio, rol.value)
    return usuario


def cambiar_contrasena(sesion: Session, usuario: Usuario, nueva: str) -> None:
    revisar_contrasena(nueva)
    usuario.contrasena_hash = cifrar_contrasena(nueva)
    # Cambiar la contraseña cierra las demás sesiones. Es el gesto que
    # espera quien la cambia porque cree que alguien entró.
    cerrar_todas(sesion, usuario)
    sesion.commit()


def hay_usuarios(sesion: Session) -> bool:
    return sesion.scalar(select(Usuario.id).limit(1)) is not None


# --- entrar y salir --------------------------------------------------------


def ingresar(
    sesion: Session,
    correo: str,
    contrasena: str,
    *,
    codigo: str | None = None,
    origen: str | None = None,
    agente: str | None = None,
) -> tuple[Usuario, str]:
    """Devuelve el usuario y el token de sesión. El token no se guarda.

    El mensaje de error es el mismo para un correo que no existe y para una
    contraseña mala, a propósito: distinguirlos convierte la pantalla de
    entrada en una forma de averiguar quién tiene cuenta.
    """
    ahora = ahora_peru_naive()
    limpio = (correo or "").strip().lower()
    usuario = sesion.scalar(select(Usuario).where(Usuario.correo == limpio))

    if usuario is None:
        # Se gasta el mismo trabajo que en un intento real: si no, el
        # tiempo de respuesta delata qué correos existen.
        _derivar("da igual", b"0123456789abcdef", SCRYPT_N, SCRYPT_R, SCRYPT_P)
        raise ErrorDeUsuario("Correo o contraseña incorrectos.")

    if usuario.esta_trabada(ahora):
        faltan = int((usuario.trabada_hasta - ahora).total_seconds() // 60) + 1
        raise ErrorDeUsuario(
            f"Demasiados intentos fallidos. Vuelve a probar en {faltan} minuto(s)."
        )

    if not verificar_contrasena(contrasena or "", usuario.contrasena_hash):
        usuario.intentos_fallidos = (usuario.intentos_fallidos or 0) + 1
        if usuario.intentos_fallidos >= INTENTOS_ANTES_DE_TRABAR:
            usuario.trabada_hasta = ahora + timedelta(minutes=MINUTOS_TRABADA)
            registro.warning("Cuenta trabada por intentos fallidos: %s", limpio)
        sesion.commit()
        raise ErrorDeUsuario("Correo o contraseña incorrectos.")

    if not usuario.activo:
        raise ErrorDeUsuario("Esa cuenta está desactivada.")

    if usuario.totp_activo:
        if not (codigo or "").strip():
            raise FaltaSegundoFactor("Falta el código de tu aplicación de autenticación.")
        secreto = secretos.descifrar(usuario.totp_secreto)
        paso = dos_pasos.verificar(secreto, codigo, ultimo_paso_usado=usuario.totp_paso or 0)
        if paso is None:
            # Un código malo cuenta como intento fallido: sin eso, con la
            # contraseña robada quedan un millón de códigos por probar sin
            # que nada se trabe.
            usuario.intentos_fallidos = (usuario.intentos_fallidos or 0) + 1
            if usuario.intentos_fallidos >= INTENTOS_ANTES_DE_TRABAR:
                usuario.trabada_hasta = ahora + timedelta(minutes=MINUTOS_TRABADA)
                registro.warning("Cuenta trabada por códigos fallidos: %s", limpio)
            sesion.commit()
            raise ErrorDeUsuario("Ese código no vale. Mira el actual en tu aplicación.")
        usuario.totp_paso = paso

    # Entró: se limpia el contador y, si el hash quedó viejo, se rehace
    # ahora que la contraseña está a la vista por única vez.
    usuario.intentos_fallidos = 0
    usuario.trabada_hasta = None
    usuario.ultimo_ingreso = ahora
    if hay_que_recifrar(usuario.contrasena_hash):
        usuario.contrasena_hash = cifrar_contrasena(contrasena)

    token = secrets.token_urlsafe(32)
    sesion.add(
        SesionAbierta(
            huella=_huella(token),
            usuario_id=usuario.id,
            creada_en=ahora,
            vista_en=ahora,
            expira_en=ahora + timedelta(hours=HORAS_INACTIVIDAD),
            origen=(origen or "")[:60] or None,
            agente=(agente or "")[:200] or None,
        )
    )
    sesion.commit()
    registro.info("Ingreso: %s desde %s", limpio, origen or "?")
    return usuario, token


# --- el segundo factor -----------------------------------------------------


def iniciar_dos_pasos(sesion: Session, usuario: Usuario) -> dos_pasos.Alta2FA:
    """Genera el secreto y lo deja EN ESPERA: no protege nada todavía.

    Activarlo recién cuando el teléfono demostró tener el secreto —con un
    código válido— es lo que evita la peor versión de esto: una cuenta que
    exige un código que ningún aparato puede dar.
    """
    alta = dos_pasos.preparar(usuario.correo)
    usuario.totp_secreto = secretos.cifrar(alta.secreto)
    usuario.totp_activo = False
    usuario.totp_paso = 0
    sesion.commit()
    return alta


def confirmar_dos_pasos(sesion: Session, usuario: Usuario, codigo: str) -> None:
    """El teléfono demostró tener el secreto: desde acá, el código se exige."""
    if not usuario.totp_secreto:
        raise ErrorDeUsuario("Primero genera el código QR y escanéalo.")
    secreto = secretos.descifrar(usuario.totp_secreto)
    paso = dos_pasos.verificar(secreto, codigo)
    if paso is None:
        raise ErrorDeUsuario("Ese código no vale. Escanea el QR y escribe el que muestra ahora.")
    usuario.totp_activo = True
    usuario.totp_paso = paso
    sesion.commit()
    registro.info("Segundo factor activado: %s", usuario.correo)


def quitar_dos_pasos(sesion: Session, usuario: Usuario) -> None:
    """Lo apaga y borra el secreto. El secreto viejo no se reusa jamás."""
    usuario.totp_secreto = None
    usuario.totp_activo = False
    usuario.totp_paso = 0
    cerrar_todas(sesion, usuario)
    sesion.commit()
    registro.info("Segundo factor desactivado: %s", usuario.correo)


def usuario_de_sesion(sesion: Session, token: str | None) -> Usuario | None:
    """Quién es el dueño de ese token, si la sesión sigue viva.

    De paso corre la caducidad hacia adelante: quien está trabajando no
    debería quedarse fuera a media tarde.
    """
    if not token:
        return None
    fila = sesion.scalar(select(SesionAbierta).where(SesionAbierta.huella == _huella(token)))
    if fila is None:
        return None

    ahora = ahora_peru_naive()
    if ahora >= fila.expira_en or ahora - fila.creada_en > timedelta(days=DIAS_MAXIMO):
        sesion.delete(fila)
        sesion.commit()
        return None

    usuario = sesion.get(Usuario, fila.usuario_id)
    if usuario is None or not usuario.activo:
        sesion.delete(fila)
        sesion.commit()
        return None

    fila.vista_en = ahora
    fila.expira_en = ahora + timedelta(hours=HORAS_INACTIVIDAD)
    sesion.commit()
    return usuario


def cerrar(sesion: Session, token: str | None) -> bool:
    if not token:
        return False
    fila = sesion.scalar(select(SesionAbierta).where(SesionAbierta.huella == _huella(token)))
    if fila is None:
        return False
    sesion.delete(fila)
    sesion.commit()
    return True


def cerrar_todas(sesion: Session, usuario: Usuario) -> int:
    filas = sesion.scalars(
        select(SesionAbierta).where(SesionAbierta.usuario_id == usuario.id)
    ).all()
    for fila in filas:
        sesion.delete(fila)
    sesion.commit()
    return len(filas)


def limpiar_vencidas(sesion: Session) -> int:
    """Las que ya no valen. Nadie las mira, pero ocupan y ensucian."""
    ahora = ahora_peru_naive()
    filas = sesion.scalars(select(SesionAbierta).where(SesionAbierta.expira_en < ahora)).all()
    for fila in filas:
        sesion.delete(fila)
    if filas:
        sesion.commit()
    return len(filas)


def _huella(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


__all__ = [
    "PERMISOS",
    "ErrorDeUsuario",
    "FaltaSegundoFactor",
    "Permiso",
    "Rol",
    "SesionAbierta",
    "Usuario",
    "asignar_negocio",
    "cambiar_contrasena",
    "cerrar",
    "cerrar_todas",
    "cifrar_contrasena",
    "confirmar_dos_pasos",
    "crear_usuario",
    "generar_contrasena",
    "hay_usuarios",
    "ingresar",
    "iniciar_dos_pasos",
    "limpiar_vencidas",
    "quitar_dos_pasos",
    "usuario_de_sesion",
    "verificar_contrasena",
]
