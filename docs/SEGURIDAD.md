# Seguridad de MINAT

MINAT guarda certificados digitales con los que se puede emitir a nombre de un RUC. Este documento dice qué protege cada capa, qué se verificó con pruebas y qué falta.

Estados: **IMPLEMENTADO** (con prueba), **PENDIENTE**, **BLOQUEADO**.

## Los 20 puntos del pedido

| # | Requisito | Cómo está hoy | Estado |
| --- | --- | --- | --- |
| 1 | Autenticación robusta | Sesión por cookie para personas; llave por negocio para la caja; llave por equipo para el salón del local (se enlaza con un código de un solo uso y solo sirve para el salón); llave de instalación para el central | IMPLEMENTADO |
| 2 | Autorización por rol, empresa y sucursal | Roles (dueño, operador, contador, negocio) y alcance por negocio. **No hay sucursales** | IMPLEMENTADO (sin sucursal) |
| 3 | Segundo factor | TOTP opcional para todos, compatible con Google Authenticator | IMPLEMENTADO. Obligarlo para cuentas de MINAT: PENDIENTE |
| 4 | Contraseñas | scrypt con sal propia por cuenta; nunca en claro | IMPLEMENTADO |
| 5 | Cifrado de certificados y credenciales | Fernet con `MINAT_LLAVE_MAESTRA`. Sin llave quedan en claro; producción ahora **exige** la llave | IMPLEMENTADO (`62812d1`) |
| 6 | Llaves maestras | MINAT ya admite la llave de firma en otra ruta y cifrada (`015f2fc`). Hoy sigue sin frase dentro de OneDrive | IMPLEMENTADO el soporte; moverla: BLOQUEADO (ver abajo) |
| 7 | Fuerza bruta | Cuenta trabada 15 minutos tras 5 intentos | IMPLEMENTADO |
| 8 | Validación de entradas | Pydantic con `extra="forbid"` en lo que llega a la API | IMPLEMENTADO |
| 9 | Inyección SQL | SQLAlchemy con parámetros; el único SQL en texto (`reservar_correlativo`) usa parámetros con nombre | IMPLEMENTADO |
| 10 | CORS restrictivo | Solo orígenes configurados y la red local; sin credenciales | IMPLEMENTADO |
| 11 | SSRF | Cada pedido del actualizador, redirecciones incluidas, pasa por una regla: nunca a este equipo (127.x) ni a direcciones internas (169.254.x, multicast); hacia internet solo por HTTPS; la red del local o Tailscale, solo en beta o si el `.env` lo permite (`MINAT_ACTUALIZACION_RED_PRIVADA`). Se mira a qué IP resuelve el nombre. La consola rechaza una fuente que no pase la regla | IMPLEMENTADO (REAUD-04) |
| 12 | XXE y parsers XML | Todo XML que llega de afuera pasa por `xml_seguro.leer`. Probado con un ataque real contra un archivo | IMPLEMENTADO (`a4e13b8`) |
| 13 | Rutas administrativas | Auditoría automática de las 70 rutas. Se corrigieron el central y la configuración de consulta | IMPLEMENTADO (`12c32f1`) |
| 14 | Tokens y sesiones | En la base solo la huella de la sesión; vencen a las 8 horas sin uso | IMPLEMENTADO |
| 15 | Acceso a archivos | La descarga de XML/CDR compone la ruta contra la carpeta del negocio; un `..` no sale de ahí | IMPLEMENTADO |
| 16 | Auditoría | `accesos` registra quién miró o cambió cada negocio; `comprobante_eventos`, cada cambio de estado | IMPLEMENTADO |
| 17 | Respaldos cifrados | La foto de la base va **cifrada** (Fernet, con una llave derivada de la maestra por HKDF). El espejo de XML y CDR no, a propósito: son los comprobantes mismos y tienen que leerse sin MINAT; los `.pfx` van protegidos por su contraseña. `revisar_produccion` avisa si la foto va sin cifrar o si el respaldo está en el mismo disco | IMPLEMENTADO (MIN-05) |
| 18 | Recuperación ante desastres | Foto de la base cada hora, restauración que adelanta las series y ensayo automático con evidencia (ver abajo) | PROBADO LOCALMENTE |
| 19 | Actualizaciones verificadas | Manifiesto firmado y SHA-256 por archivo | IMPLEMENTADO (depende del punto 6) |
| 20 | Aislamiento entre negocios | Toda ruta con RUC verifica el alcance. Una cuenta de negocio recibe 404, no 403, para un RUC ajeno. Un equipo del salón solo ve el estado de su negocio (`tests/test_salon.py`) | IMPLEMENTADO |

## Producción: los candados

Para emitir comprobantes reales, una instalación necesita todo esto a la vez. Está probado en `tests/test_ambientes.py` y `tests/test_licencia.py`.

1. `SUNAT_ENV=produccion` escrito exactamente así (un valor desconocido no emite).
2. `SUNAT_ALLOW_PRODUCTION=true`, puesto a propósito por quien habilita el local.
3. `MINAT_LLAVE_MAESTRA` configurada, para que la Clave SOL no quede en claro.
4. `MINAT_RESPALDO_RUTA` configurada (MIN-02). Sin respaldo no se gasta un número nuevo. Informar y reintentar lo ya emitido sigue funcionando, porque dejarlo sin informar sería la infracción.
5. Licencia vigente del negocio (MIN-09). En producción se exige sin configurar nada; `MINAT_EXIGIR_LICENCIA=false` la apaga a propósito, y `revisar_produccion` lo marca.

## La red del local

Lo que encontró la auditoría precomercial (MIN-01): la app de escritorio escuchaba en `0.0.0.0` por HTTP y en modo desarrollo. En el wifi del local viajaban en claro la contraseña, la cookie de sesión y la llave de la caja, y `/docs` publicaba el mapa entero de la API.

Ahora:

- **Sin pedirlo, MINAT atiende solo a este equipo** (`127.0.0.1`). La app de escritorio arranca con `APP_ENV=production`: sin depuración y sin `/docs`.
- **Las tablets entran solo por HTTPS** (`MINAT_RED_LOCAL=true`, puerto `MINAT_PUERTO_RED`, 8443). Cada instalación crea su propia autoridad (`data/tls/`, diez años) y un certificado del servidor para sus IP, que se rehace solo si el router le cambia la IP. La autoridad se instala una vez en cada tablet (`/api/v1/red/confianza.crt`; `COMO-CONECTAR.txt` trae los pasos y la huella SHA-256 para comprobarla). Las llaves privadas van cifradas con la llave maestra y no viajan en el respaldo: una PC restaurada crea su autoridad y las tablets la vuelven a instalar.
- **Fuera de desarrollo, HTTP plano solo desde este mismo equipo.** Una petición HTTP que llega de otra IP recibe 403, aunque alguien abra el puerto a mano. Detrás de un proxy declarado (`APP_PROXY`), vale el esquema que el proxy informa.
- **La cookie de sesión lleva `Secure`**, salvo en la ventana de esta misma PC (HTTP a `127.0.0.1`, que no sale de la máquina).
- `run.py` se niega a arrancar con HTTP en `0.0.0.0` fuera de desarrollo y sin proxy. Antes avisaba y arrancaba igual.
- Detrás de un proxy, sus cabeceras (IP real y esquema) se creen solo si vienen de `APP_PROXY_IPS` (por defecto `127.0.0.1`). Antes se les creía viniendo de cualquiera, y un cliente que llegara directo podía decir que venía por HTTPS (REAUD-03). `revisar_produccion` marca GRAVE un `*`.

Probado en `tests/test_red_segura.py` y, de punta a punta, con el servidor de verdad: HTTPS por la IP de la red valida contra la autoridad local, sin ella la conexión se rechaza, y por HTTP en la IP de la red nadie escucha.

## El salón del local

Hasta el 28/10/2026 el sistema del local (mozo, cocina, caja) sincronizaba sus equipos por un servicio en internet, con una clave pública dentro de la página y reglas que dejaban leer y escribir a cualquiera que la tuviera; el repositorio de ese sistema, además, era público. Ese día el repositorio pasó a privado y la sincronización pasó a MINAT, en la red del local (`app/negocios/salon.py`):

- solo entra un equipo enlazado con un código de un solo uso que da la consola, vence a los 15 minutos y no queda guardado; probar códigos al azar se frena a los 10 intentos;
- la llave de cada equipo se guarda solo como huella, no emite comprobantes ni entra a la consola, y se le quita desde la consola;
- dos equipos que guardan sobre la misma revisión no se pisan: el segundo relee.

**Pendiente del dueño:** pausar o borrar el proyecto de ese servicio y cambiar su clave, que estuvo publicada. El sistema del local ya no lo usa.

## Pruebas y producción no se mezclan

Los comprobantes no guardan a qué SUNAT fueron. Una instalación que emitió en beta y pasara a producción podría informar en el resumen diario boletas de prueba como ventas. Desde el 28/10 la primera emisión anota el ambiente de la instalación y MINAT no arranca ni emite en el otro (`app/tributacion/ambiente.py`, `tests/test_ambiente.py`). Producción va en una instalación limpia ([`PILOTO.md`](PILOTO.md)).

## La constancia es del comprobante

Una constancia (CDR) solo se anota si nombra el mismo RUC, serie y número que el comprobante, y el mismo tipo cuando el nombre del XML lo trae (MIN-04, MIN-07). Vale en el primer envío, en el reintento y en el ticket del resumen diario, que además solo se consulta si es de un resumen que envió ese negocio. Una constancia que no corresponde deja el comprobante pendiente: lo peor que pasa es esperar a la de verdad. Probado en `tests/test_identidad_cdr.py` y `tests/test_ciclo_resumen.py`.

## La llave de firma de MINAT

`secretos-licencias/clave-privada.pem` firma tres cosas: las licencias, los códigos de activación y **las actualizaciones** que instalan los locales. Hoy está:

- **sin frase** (cabecera `BEGIN PRIVATE KEY`, no `ENCRYPTED`),
- **dentro de una carpeta sincronizada con OneDrive**.

Quien acceda a esa cuenta de OneDrive podría firmar una actualización válida.

Desde `015f2fc` MINAT puede usar la llave en otra ruta y cifrada. Antes no se podía: cuatro scripts la abrían desde una ruta fija y sin frase. Pasos recomendados:

1. Cifrar la llave con una frase:
   `openssl pkcs8 -topk8 -v2 aes-256-cbc -in secretos-licencias/clave-privada.pem -out C:\MINAT-firma\clave-cifrada.pem`
2. Guardarla fuera de OneDrive (en el ejemplo, `C:\MINAT-firma\`) y en el `.env` del maestro poner `MINAT_LLAVE_FIRMA=C:\MINAT-firma\clave-cifrada.pem`. La frase va en `MINAT_FRASE_FIRMA`, o mejor se escribe al momento en la terminal.
3. Probar que firma: `python -m scripts.generar_licencia --ruc 20123456789 --meses 1`.
4. Recién entonces, borrar la copia sin cifrar de la carpeta sincronizada (y de la papelera de OneDrive).
5. Si hubo alguna duda sobre la cuenta de OneDrive: generar una llave nueva, publicar una versión que confíe en ella y reemitir las licencias vigentes.

No se movió ni se tocó tu llave: es una decisión tuya, y hacerlo a medias deja a los locales sin poder actualizar.

## El respaldo y la llave maestra

La foto de la base (`MINAT_RESPALDO_RUTA/base/*.db.gz.cifrado`) va **cifrada entera** con una llave que sale de la maestra (HKDF; no es la maestra misma). Adentro, además, la contraseña de cada certificado, la Clave SOL y las llaves de las cajas siguen cifradas con la maestra. La llave no va en el respaldo, a propósito: un respaldo que se filtra no tiene que traer con qué abrirlo.

**Quién entra a la carpeta del respaldo** (REAUD-05). El espejo de XML y CDR va sin cifrar a propósito: son los comprobantes, que hay obligación de conservar y tienen que poder leerse sin MINAT ni su llave. Lo que los protege es la carpeta: solo el dueño, quien corre MINAT, el sistema y los administradores. `python -m scripts.proteger_respaldo --aplicar` saca a los demás sin tocar las reglas que niegan (OneDrive le niega a Todos borrar su carpeta). En producción, MINAT no arranca si alguien más puede entrar, y `revisar_produccion` lo marca. En la PC del desarrollo la carpeta heredaba la lectura de un grupo creado por otra herramienta (`CodexSandboxUsers`); se cerró el 28/10/2026. En OneDrive, además, la cuenta: con segundo factor y sin compartir la carpeta.

La consecuencia hay que saberla antes del desastre, no después: **sin la llave maestra original, la foto de la base no se abre.** No se recupera la numeración, ni los negocios, ni las cuentas; solo queda el espejo de XML y CDR, que va sin cifrar. La restauración lo dice ("la foto está cifrada con otra llave maestra") sin mostrar nunca un secreto. `MINAT_RESPALDO_CIFRADO=false` vuelve a la foto sin cifrar: es una decisión de quien opera, no un arreglo.

En el `.exe`, MINAT genera la llave sola la primera vez y la guarda en `MINAT-datos/.env`. El dueño ni sabe que existe. Por eso, al instalar cada local:

1. Copiar `MINAT_LLAVE_MAESTRA` de su `MINAT-datos/.env` a un gestor de contraseñas (o a un papel en lugar seguro), con el RUC del local.
2. No guardarla en la misma carpeta que el respaldo.

El respaldo también lleva los certificados (`.pfx`). Un `.pfx` está protegido por su contraseña, y esa contraseña solo está cifrada en la base: sin la llave maestra no se abre. Se respaldan igual, porque un local que pierde el disco y no encuentra su `.pfx` queda días sin emitir.

## Higiene de las pruebas

Se corrigieron dos problemas que hacían que las pruebas tocaran datos reales:

- **Escribían en `storage/` del proyecto y en el respaldo**: sobrescribieron XML de beta. Ahora `conftest.almacen_aislado` usa una carpeta temporal. Se verificó que la suite completa no toca ninguno de los 57 archivos reales.
- **Cifraban con la llave maestra del `.env`**: ahora `conftest.llave_maestra_de_prueba` fija una llave de prueba.

## Dependencias y análisis

Revisión del 28 de octubre de 2026 (MIN-11), con las herramientas en un entorno aparte para no tocar el del proyecto:

- **`pip-audit` sobre `requirements-lock.txt`**: ningún aviso en los paquetes que corren en el servidor o en el `.exe`. `setuptools` pasó de 65.5.0 a 84.2.1 (9 avisos, todos en su código para instalar paquetes) y se comprobó que el `.exe` se sigue construyendo. Quedan 38 avisos de `pillow`, que es solo de desarrollo (la prueba del QR y el ícono): la 13.0 que los corrige no existe para Python 3.10 y se actualiza junto con Python.
- **`bandit`** sobre `app`, `scripts`, `despliegue` y `run.py`: 0 de severidad alta y 0 media (las 8 que marcaba están justificadas en el código con `# nosec` y su motivo), 26 bajas (subprocess, asserts).
- **Secretos en el historial de git** (26 commits, todas las ramas): nunca entró un `.pfx`, un `.pem` ni un `.env`, ni una llave de administración, llave maestra, Clave SOL o token. Las dos coincidencias son texto de este documento y un script que imprime una variable.
- `pypdf` está instalado pero MINAT no lo usa; se recomienda desinstalarlo.
- Las versiones exactas probadas están en `requirements-lock.txt` (se regenera con `python -m scripts.congelar_dependencias`).

Desde el 28/10/2026 las herramientas son parte del proyecto (`requirements-dev.txt`) y corren juntas con `python -m scripts.auditar`, que deja un informe con fecha en `docs/analisis/` y falla si hay avisos en paquetes de producción, hallazgos medios o altos de bandit, o pruebas que no pasan. Lo mismo corre en cada subida a GitHub (`.github/workflows/calidad.yml`; todavía no corrió allá: el repositorio no se subió desde que se agregó). Cuenta como producción lo de `requirements.txt` y la ventana del `.exe` (`pywebview`), con todo lo que arrastran. Con el paso a Python 3.13 (28/10) entraron `pillow` 13 y `filelock` 4.2.4, que corrigen los avisos que quedaban (los dos eran solo de desarrollo): el informe del 28/10 no tiene **ningún aviso** en los 81 paquetes. El mismo cambio encontró que `alembic` no estaba en `requirements.txt` (estaba instalado a mano en el desarrollo): una instalación hecha desde los requisitos se quedaba sin migraciones. Ahora está declarado y en el lock.

No es una prueba de penetración ni una certificación OWASP ASVS: es lo que se puede comprobar con herramientas sobre el código.

## Qué hacer si se sospecha una filtración

1. Rotar `MINAT_ADMIN_KEY` y desactivar las cuentas comprometidas (desactivar una cuenta cierra sus sesiones).
2. Rotar `MINAT_LLAVE_MAESTRA` **solo después** de tener a mano los secretos para recargarlos: lo cifrado con la anterior no se recupera.
3. Pedir a cada negocio que cambie su Clave SOL y revocar el certificado si el `.pfx` pudo salir.
4. Correr `python -m scripts.verificar_integridad` para descartar XML alterados.
