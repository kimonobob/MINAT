# Seguridad de MINAT

MINAT guarda certificados digitales con los que se puede emitir a nombre de un RUC. Este documento dice qué protege cada capa, qué se verificó con pruebas y qué falta.

Estados: **IMPLEMENTADO** (con prueba), **PENDIENTE**, **BLOQUEADO**.

## Los 20 puntos del pedido

| # | Requisito | Cómo está hoy | Estado |
| --- | --- | --- | --- |
| 1 | Autenticación robusta | Sesión por cookie para personas; llave por negocio para la caja; llave de instalación para el central | IMPLEMENTADO |
| 2 | Autorización por rol, empresa y sucursal | Roles (dueño, operador, contador, negocio) y alcance por negocio. **No hay sucursales** | IMPLEMENTADO (sin sucursal) |
| 3 | Segundo factor | TOTP opcional para todos, compatible con Google Authenticator | IMPLEMENTADO. Obligarlo para cuentas de MINAT: PENDIENTE |
| 4 | Contraseñas | scrypt con sal propia por cuenta; nunca en claro | IMPLEMENTADO |
| 5 | Cifrado de certificados y credenciales | Fernet con `MINAT_LLAVE_MAESTRA`. Sin llave quedan en claro; producción ahora **exige** la llave | IMPLEMENTADO (`62812d1`) |
| 6 | Llaves maestras | MINAT ya admite la llave de firma en otra ruta y cifrada (`015f2fc`). Hoy sigue sin frase dentro de OneDrive | IMPLEMENTADO el soporte; moverla: BLOQUEADO (ver abajo) |
| 7 | Fuerza bruta | Cuenta trabada 15 minutos tras 5 intentos | IMPLEMENTADO |
| 8 | Validación de entradas | Pydantic con `extra="forbid"` en lo que llega a la API | IMPLEMENTADO |
| 9 | Inyección SQL | SQLAlchemy con parámetros; el único SQL en texto (`reservar_correlativo`) usa parámetros con nombre | IMPLEMENTADO |
| 10 | CORS restrictivo | Solo orígenes configurados y la red local; sin credenciales | IMPLEMENTADO |
| 11 | SSRF | La fuente de actualizaciones acepta cualquier URL de un administrador de negocio. El manifiesto va firmado, así que no se puede colar código, pero el servidor hace la petición | PENDIENTE |
| 12 | XXE y parsers XML | Todo XML que llega de afuera pasa por `xml_seguro.leer`. Probado con un ataque real contra un archivo | IMPLEMENTADO (`a4e13b8`) |
| 13 | Rutas administrativas | Auditoría automática de las 70 rutas. Se corrigieron el central y la configuración de consulta | IMPLEMENTADO (`12c32f1`) |
| 14 | Tokens y sesiones | En la base solo la huella de la sesión; vencen a las 8 horas sin uso | IMPLEMENTADO |
| 15 | Acceso a archivos | La descarga de XML/CDR compone la ruta contra la carpeta del negocio; un `..` no sale de ahí | IMPLEMENTADO |
| 16 | Auditoría | `accesos` registra quién miró o cambió cada negocio; `comprobante_eventos`, cada cambio de estado | IMPLEMENTADO |
| 17 | Respaldos cifrados | `MINAT_RESPALDO_RUTA` copia XML y CDR **sin cifrar**. La carpeta de destino es la que protege | PENDIENTE |
| 18 | Recuperación ante desastres | `scripts/verificar_integridad.py` comprueba lo restaurado. No hay un ensayo documentado | PENDIENTE |
| 19 | Actualizaciones verificadas | Manifiesto firmado y SHA-256 por archivo | IMPLEMENTADO (depende del punto 6) |
| 20 | Aislamiento entre negocios | Toda ruta con RUC verifica el alcance. Una cuenta de negocio recibe 404, no 403, para un RUC ajeno | IMPLEMENTADO |

## Producción: tres candados

Para emitir comprobantes reales, una instalación necesita las tres cosas a la vez. Las tres están probadas en `tests/test_ambientes.py`.

1. `SUNAT_ENV=produccion` escrito exactamente así (un valor desconocido no emite).
2. `SUNAT_ALLOW_PRODUCTION=true`, puesto a propósito por quien habilita el local.
3. `MINAT_LLAVE_MAESTRA` configurada, para que la Clave SOL no quede en claro.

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

## Higiene de las pruebas

Se corrigieron dos problemas que hacían que las pruebas tocaran datos reales:

- **Escribían en `storage/` del proyecto y en el respaldo**: sobrescribieron XML de beta. Ahora `conftest.almacen_aislado` usa una carpeta temporal. Se verificó que la suite completa no toca ninguno de los 57 archivos reales.
- **Cifraban con la llave maestra del `.env`**: ahora `conftest.llave_maestra_de_prueba` fija una llave de prueba.

## Dependencias

- Revisadas con `pip-audit` el 27 de octubre de 2026.
- `certifi` actualizado (lo usa la conexión TLS con SUNAT).
- `pillow` (solo desarrollo) queda pendiente: su versión corregida no existe para Python 3.10.
- `pypdf` está instalado pero MINAT no lo usa; se recomienda desinstalarlo.
- Las versiones exactas probadas están en `requirements-lock.txt` (se regenera con `python -m scripts.congelar_dependencias`).

## Qué hacer si se sospecha una filtración

1. Rotar `MINAT_ADMIN_KEY` y desactivar las cuentas comprometidas (desactivar una cuenta cierra sus sesiones).
2. Rotar `MINAT_LLAVE_MAESTRA` **solo después** de tener a mano los secretos para recargarlos: lo cifrado con la anterior no se recupera.
3. Pedir a cada negocio que cambie su Clave SOL y revocar el certificado si el `.pfx` pudo salir.
4. Correr `python -m scripts.verificar_integridad` para descartar XML alterados.
