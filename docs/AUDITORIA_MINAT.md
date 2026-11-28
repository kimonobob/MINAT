# Auditoría de MINAT 0.4.6

Fecha: 27 de octubre de 2026. Rama de trabajo: `minat-1.0` (local, sin publicar en GitHub).

Este documento se basa en el código y en pruebas ejecutadas, no en el informe anterior. Donde el informe decía algo distinto a lo encontrado, se corrige abajo.

## Resumen

- Se encontraron **41 problemas**. **29 quedaron corregidos**, cada uno con su prueba (en los de comportamiento, la falla se reprodujo antes de arreglarla), **7 quedan pendientes** y **5 están bloqueados** porque dependen de algo que solo tú puedes dar (credenciales de producción, una decisión, acceso a OneDrive).
- El hallazgo más grave del lado tributario: **el resumen diario de boletas no pasaba la validación de SUNAT** (error 2992). Lo encontró la prueba en vivo contra SUNAT beta. Corregido y verificado en beta.
- El más grave de seguridad: **una cuenta de negocio podía listar las instalaciones de todos los locales y registrar una nueva, quedándose con su llave**. Corregido.
- El más grave de operación: **la base de datos no se respaldaba nunca**. Los XML y CDR sí salían al respaldo, pero no la numeración, los negocios, las cuentas ni los certificados: con el disco quemado no había cómo restaurar, y MINAT habría vuelto a numerar desde el 1. Corregido (puntos 34 a 41) y comprobado con un ensayo real de restauración.
- Pruebas: de 725 a **837 aprobadas**, 0 fallidas. Lo más importante no es el número, sino que cada problema corregido tiene una prueba que lo reproduce.
- **MINAT no está listo para un piloto comercial.** Ver la sección "Qué falta para el piloto".

## Verificación de lo que decía el informe

| Afirmación del informe | Lo que se encontró |
| --- | --- |
| Versión 0.4.6 | Correcto: `pyproject.toml`, `app/core/config.py` y el instalador dicen 0.4.6 |
| 22 boletas aceptadas en beta | **Inexacto**: son 21 boletas y 1 factura aceptadas, del 27 y 28 de agosto |
| 725 de 726 pruebas aprobadas | Al empezar ya eran 725 de 725: la prueba de la fecha fija había sido corregida la noche anterior |
| Resumen diario funcionando | **Falso hoy**: nunca se había enviado un resumen desde esta base, y SUNAT beta lo rechazaba (2992) |

## Tabla de hallazgos

Estados: **IMPLEMENTADO** (código + prueba local), **PROBADO EN SUNAT BETA**, **PENDIENTE**, **BLOQUEADO**.

| # | Problema | Severidad | Archivo | Impacto | Solución | Estado |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | El resumen diario no llevaba la tasa del IGV por línea | Crítica | `app/tributacion/sunat/resumen_builder.py` | SUNAT rechazaba el resumen entero (2992): las boletas del negocio no se podían informar por resumen | `cbc:Percent` con la tasa de cada boleta, leída de lo emitido | PROBADO EN SUNAT BETA (`ec19fed`) |
| 2 | Las rutas del central dejaban pasar a cuentas de negocio | Alta | `app/api/routes/central.py` | El dueño de un local veía los demás locales y registraba instalaciones con llave | Exigir cuenta de MINAT; el alta pide CARPETA | IMPLEMENTADO (`12c32f1`) |
| 3 | Una excepción de SUNAT (0100-0999) se registraba como rechazo | Alta | `app/tributacion/emision.py` | En una factura, la caja gastaba otro número para un comprobante que no tenía nada malo | `cdr.fallo_definitivo`: solo 1000-3999 es rechazo; lo demás queda pendiente | IMPLEMENTADO (`ea98757`) |
| 4 | El registro se escribía después de la respuesta de SUNAT | Alta | `app/tributacion/emision.py` | Si el proceso moría esperando, el número quedaba gastado sin registro ni reintento | La fila se escribe como pendiente antes de enviar | IMPLEMENTADO (`ea98757`) |
| 5 | `SUNAT_ENV` distinto de "beta" era producción | Alta | `app/tributacion/emision.py` | Un error de tipeo ("prueba", "betta") emitía comprobantes reales | Tres ambientes válidos; cualquier otro no emite | IMPLEMENTADO (`0a75277`) |
| 6 | Las pruebas escribían en `storage/` real y en el respaldo | Alta | `tests/conftest.py`, `app/tributacion/almacen.py` | Sobrescribieron los XML de B001-1 y B001-2 de beta y sus copias de respaldo | `MINAT_ALMACEN` configurable; todas las pruebas en carpeta temporal | IMPLEMENTADO (`9835a3c`) |
| 7 | Código de 0.4.6 y del reintento sin versionar | Alta | todo el repo | Si se perdía la carpeta, se perdía el código que corre en los locales | Commit en la rama `minat-1.0` | IMPLEMENTADO (`7025b1e`) |
| 8 | La llave privada que firma licencias, activaciones y **actualizaciones** está sin cifrar dentro de una carpeta de OneDrive | Alta | `secretos-licencias/clave-privada.pem` | Quien acceda a la cuenta de OneDrive puede firmar actualizaciones que los locales instalarían | MINAT ya la acepta en otra ruta y cifrada (`015f2fc`); falta moverla y cifrarla (pasos en `SEGURIDAD.md`) | BLOQUEADO (decisión y acción tuya) |
| 9 | Un rechazo en la constancia conservaba la referencia de la venta | Media | `app/tributacion/emision.py` | La caja no podía volver a cobrar esa cuenta corregida | Se suelta la referencia en todo rechazo | IMPLEMENTADO (`ea98757`) |
| 10 | Respuesta ilegible de SUNAT daba error 500 sin registro | Media | `app/tributacion/emision.py` | Comprobante quizá aceptado, pero sin rastro | Queda pendiente y se reintenta | IMPLEMENTADO (`ea98757`) |
| 11 | Un contador de MINAT podía cambiar el token de consulta RUC/DNI | Media | `app/api/routes/maestro.py` | Un rol de solo lectura escribía en el `.env` | Exige ADMINISTRAR | IMPLEMENTADO (`12c32f1`) |
| 12 | `ruc_consultados` sin migración | Media | `migraciones/versions/` | Un servidor con Alembic se quedaba sin la tabla | Migración 0011 idempotente + prueba que compara migraciones contra modelos | IMPLEMENTADO (`0398bbf`) |
| 13 | No había historial de estados por comprobante | Media | `app/negocios/comprobantes.py` | No se podía explicar por qué una boleta se informó tarde | Tabla `comprobante_eventos`, llenada por un hook automático | IMPLEMENTADO (`0398bbf`) |
| 14 | `certifi` con avisos de seguridad | Media | `requirements.txt` | Es la base de confianza TLS con SUNAT | Actualizado a 2026.10.23 y fijado el mínimo | IMPLEMENTADO (`cc1f387`) |
| 15 | Sin versiones exactas de dependencias | Media | `requirements.txt` | Dos instalaciones podían diferir de lo probado | `requirements-lock.txt` (54 paquetes) y su generador | IMPLEMENTADO (`cc1f387`) |
| 16 | Producción posible sin llave maestra | Media | `app/tributacion/emision.py` | La Clave SOL real quedaría en claro en la base | Producción exige `MINAT_LLAVE_MAESTRA` | IMPLEMENTADO (`62812d1`) |
| 17 | Las pruebas cifraban con la llave maestra real del `.env` | Media | `tests/conftest.py` | Secreto real en pruebas; resultados distintos según la máquina | Llave de prueba fija para toda la suite | IMPLEMENTADO (`62812d1`) |
| 18 | Paquete `.minat` suelto en la raíz, sin ignorar | Media | `MINAT-20131312955.minat` | Trae un token de la API de RUC y la huella de una contraseña; el repo es público | `*.minat` en `.gitignore`. No se rota: nunca entró a git | IMPLEMENTADO (`7025b1e`) |
| 19 | Python 3.10 llega al fin de su soporte en octubre de 2026 | Media | entorno y `.exe` | Sin parches de seguridad del intérprete | Migrar a Python 3.12 y reconstruir el `.exe` | PENDIENTE |
| 20 | El envío a SUNAT ocurre dentro de la petición de la caja | Media | `app/tributacion/emision.py` | Con muchos locales en un servidor, hilos esperando a SUNAT | Mitigado (espera de 20 s, 200 hilos, pendiente + reintento). Cola de trabajos para el central | PENDIENTE |
| 21 | Consulta de CDR (`getStatusCdr`) sin probar en producción | Media | `app/tributacion/sunat/cliente_soap.py` | Si el formato difiere, el reintento reenvía en vez de rescatar la constancia (seguro, pero sin CDR) | Probar con credenciales reales | BLOQUEADO (credenciales de producción) |
| 22 | Sin nota de débito ni comunicación de baja | Media | `app/tributacion/domain/enums.py` | No se pueden emitir notas de débito ni dar de baja por RA | Implementar con sus pruebas beta | PENDIENTE |
| 23 | El resumen incluye boletas ya enviadas una por una | Media | `app/negocios/consultas.py` | Beta lo acepta (verificado). Producción no verificado | Confirmar en el piloto y con un contador | PENDIENTE |
| 24 | XML de B001-1 y B001-2 (beta) reemplazados por las pruebas | Media | `storage/xml/20123456789/` | Se perdieron los originales; son de beta, sin valor tributario. El ensayo de restauración confirmó que tampoco están en el respaldo: las dos copias son de pruebas, distintas entre sí | Recuperar del historial de versiones de OneDrive | BLOQUEADO (acceso a OneDrive) |
| 25 | XXE: el parser por defecto dependía de la versión de lxml | Baja | `cdr.py`, `cliente_soap.py`, `representacion.py` | No explotable con lxml 6.1.2 (probado con un ataque real) | Lector XML explícito sin entidades ni red | IMPLEMENTADO (`a4e13b8`) |
| 26 | `alembic` apagaba los logs del proceso | Baja | `migraciones/env.py` | Errores silenciosos al migrar desde un script | `disable_existing_loggers=False` | IMPLEMENTADO (`0398bbf`) |
| 27 | `pillow` con avisos de seguridad | Baja | `requirements-dev.txt` | Solo desarrollo; no entra al `.exe` | La versión corregida (13) no existe para Python 3.10 | PENDIENTE (con el punto 19) |
| 28 | `pypdf` con avisos, instalado pero no usado | Baja | `.venv` | Ninguno en MINAT | Desinstalarlo del entorno | PENDIENTE (tu autorización) |
| 29 | La fuente de actualizaciones acepta cualquier URL | Baja | `app/api/routes/maestro.py` | Un administrador de negocio hace que el servidor pida una URL arbitraria (SSRF). El manifiesto va firmado | Lista de hosts permitidos o bloqueo de rangos internos | PENDIENTE |
| 30 | `_claves_render.json` suelto | Baja | raíz | Verificado: 336 identificadores de la consola, ningún secreto | En `.gitignore` | IMPLEMENTADO (`7025b1e`) |
| 31 | Prueba con fecha fija caducada | Baja | `tests/test_panel.py` | Fallaba desde el 23 de septiembre | Ya corregida antes de esta auditoría | IMPLEMENTADO |
| 32 | Las pruebas en vivo no tenían interruptor propio | Baja | `tests/test_beta_real.py` | Bastaba `-m beta` para hablar con SUNAT | Exigen `SUNAT_ENABLE_LIVE_TESTS=true` | IMPLEMENTADO (`0a75277`) |
| 33 | Sin evidencia de funcionamiento en producción | Crítica para vender | n/a | No se sabe si un comprobante real pasa | Piloto con un negocio real habilitado | BLOQUEADO (RUC, certificado y Clave SOL reales) |
| 34 | La base de datos no se respaldaba nunca | Crítica | `app/tributacion/almacen.py` | Solo salían al respaldo los XML y CDR. Con el disco quemado se perdían la numeración, los negocios, las cuentas y los secretos; MINAT habría numerado desde el 1 y repetido números | Foto de la base cada hora si cambió, más una al cerrar (`app/core/respaldo.py`), con poda; restauración (`scripts/restaurar.py`) que adelanta las series; ensayo (`scripts/ensayo_restauracion.py`) | PROBADO LOCALMENTE (ensayo real del 27/10, ver `RELEASE_CHECKLIST.md`) |
| 35 | `reiniciar.py` copiaba solo `minat.db`, sin el WAL | Alta | `scripts/reiniciar.py` | Lo reciente vive en `minat.db-wal`: la copia de hoy no tenía ni la tabla creada hoy (15 tablas de 16) | API de respaldo de SQLite, la misma de la foto | IMPLEMENTADO |
| 36 | La copia al respaldo pisaba la que había | Alta | `app/tributacion/almacen.py` | Así se perdieron las copias de B001-1 y B001-2. Con `MINAT_ALMACEN` absoluto, la "copia" caía sobre el mismo archivo | La copia anterior queda como `.anterior-<fecha>`; ruta relativa al almacén; escritura atómica | IMPLEMENTADO |
| 37 | La copia de B001-3 en el respaldo era la de una prueba | Alta | `MINAT-respaldo/storage/xml/` | Restaurar habría traído una B001-3 que no es la emitida. La del equipo sí era la registrada | La foto a mano y la del ensayo comparan cada XML del espejo con lo registrado y reponen el bueno; la mala quedó al lado, sin borrar | IMPLEMENTADO (repuesta en el respaldo real) |
| 38 | Los certificados de 20123456789 y 20131312955 los pisaron las pruebas | Alta | `storage/certificates/` | Reescritos el 27/10 a las 01:05, el mismo minuto que B001-1 y B001-2. La contraseña guardada ya no los abre: esos dos negocios no pueden firmar | Recuperar las versiones anteriores a esa hora del historial de OneDrive, o volver a cargarlos desde la consola | BLOQUEADO (acceso a OneDrive o los certificados) |
| 39 | Un certificado que no abre no daba ninguna alerta | Alta | `app/negocios/consultas.py` | El negocio se enteraba con la primera venta rechazada en la caja. Con otra llave maestra, el panel caía con un 500 | Alerta crítica `certificado_ilegible`; el panel ya no se cae | IMPLEMENTADO |
| 40 | Un XML que la base no conoce no se detectaba | Media | `app/tributacion/integridad.py` | Hay una nota de crédito 07-B001-1 que dejó una prueba; la próxima nota de crédito B001 recibiría ese número y lo pisaría | `verificar_integridad` detecta `xml_sin_registro`, `correlativo_atrasado` y `negocio_sin_registro`. Qué hacer con ese archivo lo decides tú | IMPLEMENTADO (detección) |
| 41 | El aviso de "sin respaldo" al arrancar no existía | Baja | `app/core/config.py` | El comentario lo prometía; nadie se enteraba | Aviso al arrancar, y alerta crítica en producción sin respaldo | IMPLEMENTADO |

## Lo que se revisó y está bien

- **Numeración**: `reservar_correlativo` usa un `UPDATE ... RETURNING` atómico, más una restricción única en la base. Hay una prueba con 8 hilos y 20 reservas simultáneas que da 1 a 20 sin repetir.
- **Idempotencia por venta**: la referencia externa tiene índice único por negocio y un turno evita que dos peticiones de la misma venta emitan a la vez. Las dos cosas tienen pruebas.
- **Aislamiento entre negocios en el panel**: de 70 rutas, todas las que reciben un RUC verifican el alcance de la cuenta. El panorama y la lista de negocios filtran por alcance.
- **Contraseñas**: scrypt con sal propia, bloqueo de 15 minutos tras 5 intentos y sesión que vence a las 8 horas.
- **XML inmutable**: el XML firmado se guarda antes de enviar y se reenvía byte por byte. `scripts/verificar_integridad.py` comprueba firma y valor resumen de cada archivo.
- **Historial de git**: ningún `.env`, `.pfx`, `.pem` ni base de datos entró nunca a git (`git log --all`). No hace falta rotar secretos por exposición en el repositorio.

## Secretos: qué rotar

No se encontró ningún secreto publicado en git. No se mostró ningún valor durante la auditoría.

- **No hace falta rotar** por exposición en el repositorio.
- **Recomendado mover** fuera de OneDrive: `secretos-licencias/clave-privada.pem`, sin cifrar (es la llave que firma las actualizaciones). Además el `.env` (llave maestra y llave de administración), `storage/admin_key.txt` y `storage/certificates/*.pfx`.
- **Rotar el token de la API de RUC** solo si el archivo `.minat` se compartió por correo o chat.

## Qué falta para el piloto

Ver `docs/RELEASE_CHECKLIST.md`. En corto:

1. Proteger la llave de firma (punto 8).
2. RUC real, certificado registrado, usuario secundario SOL e inscripción como emisor electrónico.
3. Probar en producción la consulta de CDR y el resumen con boletas ya enviadas.
4. Migrar a Python 3.12 y reconstruir el `.exe`.
5. Recuperar los dos certificados que pisaron las pruebas (punto 38) y guardar la llave maestra de cada local fuera del equipo: sin ella, un respaldo restaurado no firma.
