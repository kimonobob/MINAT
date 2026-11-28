from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "MINAT"
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    APP_DESCRIPTION: str = "Motor Integrado de Negocios y Automatización Tributaria"
    # La versión que corre esta instalación. Es contra la que el actualizador
    # compara lo que hay publicado en GitHub para saber si hay algo nuevo.
    APP_VERSION: str = "0.9.2"

    # Dónde escucha el servicio.
    #
    # 127.0.0.1 es lo correcto en desarrollo y en la máquina de un local:
    # solo se llega desde ahí. 0.0.0.0 hace falta cuando hay un proxy
    # delante que termina el HTTPS y reparte.
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000

    # Cuántas peticiones puede atender a la vez.
    #
    # Las rutas de MINAT son sincrónicas: cada una ocupa un hilo del pool
    # mientras dura. Y una emisión pasa la mayor parte de su vida
    # **esperando a SUNAT**, sin hacer nada. Con el valor por defecto de
    # 40, cuarenta emisiones lentas dejan al resto en cola.
    #
    # Subirlo es barato justamente porque esos hilos están dormidos, no
    # calculando. No es la solución definitiva —esa es sacar la emisión a
    # una cola de trabajos— pero corre el techo de 40 a 200 sin cambiar la
    # arquitectura.
    APP_HILOS: int = 200

    # Cuánto se espera a SUNAT antes de darla por caída, en segundos.
    #
    # El manual admite hasta 60, pero un envío que tarda más de 20 casi
    # siempre no va a volver, y mientras tanto retiene un hilo. Con veinte
    # locales, ese detalle es la diferencia entre una demora y un servicio
    # caído.
    SUNAT_ESPERA: float = 20.0

    # Hay un proxy delante (Caddy, nginx) que pasa X-Forwarded-For.
    #
    # Encenderlo SIN proxy es peor que dejarlo apagado: cualquiera podría
    # mandar esa cabecera y escribir en el registro de accesos la dirección
    # que se le antoje.
    APP_PROXY: bool = False

    # Desde qué direcciones se creen esas cabeceras: la del proxy, separadas
    # por comas (IP o red, "10.0.0.5,10.0.0.0/24"). Por defecto, el proxy en
    # el mismo equipo. "*" le cree a cualquiera, y un cliente que llegue
    # directo podría hacerse pasar por HTTPS: revisar_produccion lo marca.
    APP_PROXY_IPS: str = "127.0.0.1"

    DATABASE_URL: str = "sqlite:///./data/minat.db"

    # A qué SUNAT se le habla. Tres valores, y nada más:
    #
    # - "simulado": no sale a la red. Una SUNAT de mentira acepta todo, para
    #   demostraciones, capacitar a una cajera o trabajar sin internet. Lo
    #   emitido así no tiene ningún valor y lo dice en su descripción.
    # - "beta": el servicio de pruebas de SUNAT. Revisa de verdad, no registra.
    # - "produccion": comprobantes reales. Además exige SUNAT_ALLOW_PRODUCTION.
    #
    # Antes, cualquier valor distinto de "beta" era producción: un "Beta" o un
    # "prueba" mal escrito emitía comprobantes reales. Ahora un valor que no
    # es uno de los tres no emite nada.
    SUNAT_ENV: str = "beta"
    SUNAT_RUC: str = ""
    SUNAT_USER: str = ""
    SUNAT_PASSWORD: str = ""

    # El segundo candado de producción. SUNAT_ENV=produccion solo no basta:
    # hace falta además esto en true, puesto a propósito por quien habilita
    # el local después de revisar certificado, clave SOL e inscripción.
    SUNAT_ALLOW_PRODUCTION: bool = False

    # Las direcciones de SUNAT, configurables para no tenerlas repetidas en
    # el código. El WSDL es la misma dirección terminada en "?wsdl"; si se
    # pega así, MINAT le quita el "?wsdl".
    SUNAT_BETA_URL: str = "https://e-beta.sunat.gob.pe/ol-ti-itcpfegem-beta/billService"
    SUNAT_PRODUCCION_URL: str = "https://e-factura.sunat.gob.pe/ol-ti-itcpfegem/billService"
    SUNAT_CONSULTA_URL: str = "https://e-factura.sunat.gob.pe/ol-it-wsconscpegem/billConsultService"

    # Usuario y clave de BETA. Son los públicos que publica SUNAT en el manual
    # del programador ([RUC]MODDATOS / MODDATOS): no son un secreto. Nunca se
    # pone acá una Clave SOL real.
    SUNAT_BETA_USERNAME: str = "MODDATOS"
    SUNAT_BETA_PASSWORD: str = "MODDATOS"

    # Las pruebas que hablan con SUNAT beta de verdad (`pytest -m beta` y
    # scripts/pruebas_beta.py) no corren si esto no está en true.
    SUNAT_ENABLE_LIVE_TESTS: bool = False

    CERTIFICATE_PATH: str = ""
    CERTIFICATE_PASSWORD: str = ""

    # Llave del panel maestro. Vacía significa panel maestro apagado: nunca
    # hay una por defecto, porque una llave por defecto es una llave pública.
    MINAT_ADMIN_KEY: str = ""

    # Desde qué páginas se puede llamar a la API con un navegador.
    #
    # La consola y la caja de MINAT no necesitan esto: se sirven desde el
    # mismo origen. Hace falta para el sistema del local —el POS del negocio,
    # que corre en su propio servidor— porque para el navegador es un
    # tercero y sin permiso explícito no le deja ni mandar la llave.
    #
    # Lista separada por comas: "http://127.0.0.1:8787,http://192.168.1.50:8787"
    MINAT_ORIGENES: str = ""

    # Servicio de consulta de RUC, para llenar el alta escribiendo solo el
    # número. SUNAT no publica una API libre; lo que hay son servicios que
    # consultan por ti y piden token.
    #
    # Si la dirección lleva {ruc}, se reemplaza; si no, se agrega ?numero=.
    # Vacío = los datos del alta se escriben a mano, que funciona igual.
    MINAT_RUC_API_URL: str = ""
    MINAT_RUC_API_TOKEN: str = ""

    # Tipo de cambio del día, obligatorio en las facturas en dólares.
    #
    # Si la dirección lleva {fecha}, se reemplaza por AAAA-MM-DD; si no, se
    # agrega ?date=. Vacío = la caja tiene que mandar `tipo_cambio` en la
    # solicitud, porque MINAT no se inventa uno.
    #
    # El token cae al de RUC si no se pone: suele ser el mismo proveedor.
    MINAT_TIPO_CAMBIO_API_URL: str = ""
    MINAT_TIPO_CAMBIO_API_TOKEN: str = ""

    # Consulta de DNI, para que la caja no teclee el nombre del cliente.
    #
    # Va por el servidor y no por el navegador a propósito: si la caja
    # consultara directo, el token quedaría a la vista de cualquiera que
    # abra las herramientas del navegador.
    #
    # Si la dirección lleva {dni}, se reemplaza; si no, se agrega ?numero=.
    # Vacío = el nombre se escribe a mano, que funciona igual.
    MINAT_DNI_API_URL: str = ""
    MINAT_DNI_API_TOKEN: str = ""

    # Llave maestra con la que se cifran los secretos de los negocios: la
    # contraseña de su certificado y su clave SOL.
    #
    # Va en el ENTORNO del servidor, nunca en la base: lo que abre los
    # secretos no puede vivir con los secretos. Sin ella MINAT funciona
    # igual pero guarda en claro, que es aceptable cuando el certificado ya
    # está en la misma máquina del local, y no lo es cuando un servidor
    # aloja los de varios negocios.
    #
    # Genera una con:  python -m scripts.llave_maestra
    MINAT_LLAVE_MAESTRA: str = ""

    # --- MINAT Central: ver todas las instalaciones desde un sitio --------
    #
    # Cada local corre su propio MINAT y manda hacia AFUERA un resumen de
    # cómo le va. Sale del local en vez de que el central entre, y por eso
    # no hay que abrir puertos ni tocar el router de ningún negocio.
    #
    # Vacío = esta instalación no reporta a nadie, que es lo correcto para
    # la máquina de desarrollo y para un local suelto.
    MINAT_CENTRAL_URL: str = ""
    MINAT_CENTRAL_LLAVE: str = ""
    MINAT_CENTRAL_MINUTOS: int = 10

    # Cada cuántos minutos se reintentan, solos, los comprobantes que no
    # llegaron a SUNAT (se cortó internet, SUNAT estaba caída).
    #
    # Sin esto un pendiente se queda pendiente hasta que alguien se acuerde,
    # y un comprobante que nunca se informa es una infracción del dueño del
    # negocio, no nuestra. 0 lo apaga.
    MINAT_REINTENTO_MINUTOS: int = 5

    # Dónde se copia cada XML firmado y cada constancia, apenas se emiten.
    #
    # El XML es el comprobante y el CDR es la prueba de que SUNAT lo recibió;
    # hay obligación de conservarlos, y un disco quemado se lleva la
    # contabilidad del año. Apuntando esto a una carpeta sincronizada
    # (OneDrive, Drive, un disco de red) el respaldo sale del local solo.
    #
    # Vacío = sin respaldo, y MINAT lo dice al arrancar en vez de callarse.
    MINAT_RESPALDO_RUTA: str = ""

    # Cada cuántos minutos se saca una foto de la base hacia
    # MINAT_RESPALDO_RUTA/base, solo si cambió desde la anterior.
    #
    # Los XML y CDR salen al respaldo apenas se emiten, pero la base no: ahí
    # viven la numeración, los negocios, las cuentas y los secretos. Sin
    # foto de la base no hay restauración posible, y con una vieja MINAT
    # repetiría números. 0 = solo a mano (python -m scripts.respaldar).
    MINAT_RESPALDO_MINUTOS: int = 60

    # La foto de la base va cifrada (con una llave derivada de la maestra):
    # quien entra a la carpeta sincronizada no lee correos, clientes ni la
    # numeración. La contracara: sin la MINAT_LLAVE_MAESTRA original del
    # local, esa foto no se abre. Por eso la llave maestra se guarda fuera
    # del equipo el día de la instalación. Apagarlo es una decisión de quien
    # opera, no un arreglo.
    MINAT_RESPALDO_CIFRADO: bool = True

    # Dónde viven los XML firmados, las constancias y los certificados
    # (subcarpetas xml/, cdr/ y certificates/). Relativo a la carpeta de
    # datos de la instalación, como siempre: "storage".
    #
    # Existe para que las pruebas escriban en una carpeta temporal. Antes
    # escribían en la del proyecto, con el mismo RUC de prueba y desde el
    # número 1: pisaron los XML de las boletas de beta B001-1 y B001-2, y
    # como el .env del desarrollo tenía respaldo, también sus copias. Lo
    # encontró scripts/verificar_integridad.py en su primera corrida.
    MINAT_ALMACEN: str = "storage"

    # Carpeta del sistema del local (su POS) para servirlo desde MINAT.
    #
    # Con esto el punto de venta del negocio queda en /local, en el MISMO
    # origen que la API: se acaba el CORS, no hay una dirección que
    # configurar en cada equipo y las tablets entran por una sola puerta.
    #
    # Es una ruta, no una copia: el sistema del local sigue siendo su
    # propio proyecto. MINAT no lleva dentro el POS de ningún cliente.
    MINAT_POS_RUTA: str = ""

    # Exigir licencia (suscripción) vigente para emitir. Sin decir nada, se
    # exige en producción y no en beta ni en simulado: en pruebas nadie paga
    # todavía, y en producción MINAT es un producto de pago. Antes estaba
    # apagado siempre, y un local en producción emitía sin licencia porque
    # nadie se acordó de prenderlo. Se puede forzar con true o false (un local
    # propio, por ejemplo). Sin licencia vigente el negocio deja de emitir
    # (bloqueo suave: sigue viendo y exportando lo suyo). Ver
    # `app/core/licencia.py`.
    MINAT_EXIGIR_LICENCIA: bool | None = None

    @field_validator("MINAT_EXIGIR_LICENCIA", "MINAT_ACTUALIZACION_RED_PRIVADA", mode="before")
    @classmethod
    def _vacio_es_sin_decir(cls, valor):
        # "MINAT_EXIGIR_LICENCIA=" en el .env es no haber dicho nada, no un
        # error que tumbe el arranque.
        return None if isinstance(valor, str) and not valor.strip() else valor

    # De qué repositorio de GitHub baja las actualizaciones ("dueño/repo").
    # Vacío = actualizador apagado. Los paquetes van firmados con la clave de
    # MINAT, así que aunque el repo sea público nadie puede colar código
    # ajeno. Ver `app/core/actualizacion.py`.
    MINAT_REPO_ACTUALIZACIONES: str = ""

    # Fuente de actualizaciones por URL directa, alternativa a GitHub. Apunta
    # a una carpeta servida por HTTP que tenga `manifiesto.json` y los
    # archivos (interfaz.zip, MINAT.exe). Pensada para PROBAR sin GitHub: tu
    # PC de desarrollo sirve la carpeta y el equipo la baja por la red o
    # Tailscale. Si está puesta, tiene prioridad sobre el repositorio.
    MINAT_ACTUALIZACION_URL: str = ""

    # Si las actualizaciones pueden venir de la red del local o de Tailscale
    # (http://192.168.1.36:9000). Sin decir nada: sí en beta, que es como se
    # prueba desde la PC de desarrollo, y no en producción, que actualiza
    # desde GitHub. Nunca a 127.0.0.1 ni a direcciones internas como
    # 169.254.169.254. Va en el .env: la consola no lo puede cambiar.
    MINAT_ACTUALIZACION_RED_PRIVADA: bool | None = None

    # Ruta a la llave privada de firma, SOLO en la máquina del maestro. Si
    # está presente, la consola puede generar códigos de activación y
    # licencias desde el panel maestro. Vacío = se buscan las rutas por
    # convención (ver `app/core/firma.py`); en una instalación de negocio no
    # existe, y por eso no puede firmar nada. NUNCA va dentro del .exe.
    MINAT_LLAVE_FIRMA: str = ""

    # La frase de la llave de firma, si está cifrada. Esa llave firma las
    # licencias, los códigos de activación y las ACTUALIZACIONES que
    # instalan los locales: guardarla sin frase en una carpeta sincronizada
    # deja que quien entre a esa cuenta firme una actualización válida.
    # Para cifrarla: openssl pkcs8 -topk8 -v2 aes-256-cbc -in llave.pem -out cifrada.pem
    MINAT_FRASE_FIRMA: str = ""

    # Las tablets del local entran por la IP del equipo, que cambia de red
    # en red y no se puede escribir a mano una por una. Esto admite
    # cualquier origen de red privada, que es donde vive un POS: nunca
    # internet abierto.
    MINAT_ORIGENES_RED_LOCAL: bool = True

    # Servir también a las tablets y celulares del local, por HTTPS.
    #
    # Apagado, MINAT solo atiende a este equipo (127.0.0.1). Encendido,
    # además escucha en la red del local en MINAT_PUERTO_RED, cifrado con
    # un certificado propio de esta instalación (app/core/tls_local.py) que
    # se instala una vez en cada tablet. Por HTTP plano, la contraseña, la
    # sesión y la llave de la caja viajarían en claro por el wifi: fuera de
    # desarrollo, MINAT rechaza HTTP que no venga de este mismo equipo.
    MINAT_RED_LOCAL: bool = False
    MINAT_PUERTO_RED: int = 8443

    @property
    def es_desarrollo(self) -> bool:
        return self.APP_ENV.lower().startswith("dev")

    @property
    def en_produccion(self) -> bool:
        """Si se le habla a la SUNAT de verdad (el ambiente, no los candados)."""
        return self.SUNAT_ENV.strip().lower() == "produccion"

    @property
    def exige_licencia(self) -> bool:
        """`MINAT_EXIGIR_LICENCIA` si se dijo; si no, solo en producción."""
        if self.MINAT_EXIGIR_LICENCIA is None:
            return self.en_produccion
        return self.MINAT_EXIGIR_LICENCIA

    @property
    def debug_efectivo(self) -> bool:
        """Si el servicio muestra trazas de error al cliente.

        `APP_DEBUG` solo manda en desarrollo. Fuera de ahí se ignora, y es a
        propósito: con debug encendido, cualquier error no controlado
        devuelve la traza con las rutas del servidor. Es la clase de detalle
        que se queda encendido de una copia del `.env` de pruebas y nadie
        vuelve a mirar.
        """
        return self.APP_DEBUG and self.es_desarrollo

    @property
    def origenes(self) -> list[str]:
        """Los orígenes declarados, ya partidos y limpios."""
        return [pedazo.strip() for pedazo in self.MINAT_ORIGENES.split(",") if pedazo.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
