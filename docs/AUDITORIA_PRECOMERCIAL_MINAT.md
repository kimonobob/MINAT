# Reauditoría integral de MINAT

**Fecha:** 28 de octubre de 2026
**Versión declarada:** 0.4.6
**Rama / commit:** `minat-1.0` / `380c3b440841192bacf3835112a49e67a587c9ef`
**Dictamen:** **NO APTO TODAVÍA para un piloto con comprobantes reales.** Puede continuar a una integración BETA controlada, con credenciales de prueba y supervisión.
**Preparación estimada:** **66/100**. Es una valoración de esta revisión, no una certificación ni una probabilidad de éxito.

Esta reauditoría sustituye la evaluación del commit `6aa4398b5f3218aeb56295d4b95d02e02118d5d9`. Desde entonces se añadieron HTTPS local, comprobaciones de identidad del CDR, respaldo cifrado de la base, alertas de plazos, migración asistida y controles de preparación. No se modificó código del producto durante esta revisión; se actualiza solo este informe.

## Alcance y método

Se revisaron API, autenticación, emisión y reintento, lectura de XML/CDR, base de datos y migraciones, TLS, actualizaciones, respaldos, instalación de escritorio y documentación operativa. Se ejecutaron la suite local, Ruff, formato y pip check, además de un ensayo HTTPS aislado con archivos temporales. No se abrieron archivos .env, bases de negocios, certificados o llaves reales; no se ejecutó la revisión de producción contra una instalación local, ni se contactó con SUNAT BETA/producción. La revisión estática no es un pentest, un análisis completo de dependencias ni una certificación. No se revisó visualmente la interfaz autenticada en esta ronda.

## A. Resumen ejecutivo

El estado mejoró: las pruebas locales de backend terminaron con **923 aprobadas, 1 omitida, 3 excluidas y 0 fallidas**. Ruff, formato y `pip check` también pasaron. Además, se inició el servidor HTTPS local en un proceso aislado, se confió en su CA temporal y se verificó una respuesta correcta por TLS. Esto comprueba ese camino de código; no prueba la instalación real en tabletas, la red del cliente ni una emisión SUNAT.

El riesgo de HTTP claro en la red local que aparecía en la auditoría anterior está **corregido en el código y cubierto por pruebas**: el escritorio escucha en loopback, la puerta LAN es opcional y HTTPS, y la aplicación rechaza HTTP remoto fuera de desarrollo. También se reforzó la correlación del CDR y se incorporaron avisos sobre vencimientos tributarios.

Siguen abiertos tres bloqueos prácticos. Primero, el respaldo no está configurado por defecto y el ejecutable de escritorio no ejecuta la revisión de preparación antes de abrir la aplicación. La emisión nueva en producción tiene una protección que no consume correlativos sin ruta de respaldo, pero una instalación puede abrirse sin estar lista. Segundo, el lanzador de escritorio registra y traga errores de preparación/migración y continúa; además, el modo de migración del ejecutable puede anotar la última revisión después de reconciliar tablas y columnas, sin ejecutar migraciones de datos que requiera una versión futura. Tercero, **no se envió ningún documento a SUNAT BETA ni a producción en esta reauditoría**; los tres casos BETA siguen excluidos de la corrida ordinaria.

No se detectó una vulnerabilidad crítica en la revisión estática. Esto no es un pentest ni acredita seguridad. Los bloqueos de respaldo, migración e integración son de preparación operativa y bastan para no recomendar comprobantes reales todavía.

### Nivel de uso respaldado por la evidencia

| Uso | Dictamen |
|---|---|
| Desarrollo, simulación y pruebas aisladas | **Sí.** Respaldado por la suite actual. |
| Integración BETA | **Siguiente etapa razonable.** Requiere autorización, datos de prueba y observación manual. No se ejecutó aquí. |
| Piloto supervisado con comprobantes reales | **No todavía.** Falta una instalación preparada con respaldo restaurado y evidencia de integración real. |
| Producción comercial general | **No.** Faltan operación y recuperación verificadas en instalaciones objetivo y una evaluación de seguridad más amplia. |
| SaaS o 100 negocios en varios nodos | **No demostrado.** Las tareas distribuidas, recuperación y PostgreSQL/múltiples nodos no se probaron como despliegue. |

## B. Índice de preparación

| Área | Puntos | Máximo | Evidencia y límite | Confianza |
|---|---:|---:|---|---|
| SUNAT y cumplimiento | 14 | 25 | UBL, firma, CDR, resumen, reintento y alertas probados localmente; sin respuesta BETA reproducida en esta ronda. | Media |
| Seguridad | 13 | 20 | TLS local, sesiones, controles por negocio y secretos cifrados; quedan proxy confiado, SSRF condicionado y ausencia de pentest. | Media |
| Integridad y recuperación | 12 | 15 | Copia de SQLite cifrada y restauración de pruebas; ruta vacía por defecto, espejo XML/CDR legible y sin ensayo en equipo cliente. | Media |
| Arquitectura y mantenimiento | 8 | 10 | Monolito modular apto para instalación local; migración empaquetada y tareas de varios nodos requieren trabajo. | Media-alta |
| Pruebas y calidad | 9 | 10 | 923 pruebas, Ruff, formato y dependencias consistentes; sin cobertura, análisis CVE/SAST ni BETA en vivo. | Alta para comandos ejecutados |
| Continuidad operativa | 5 | 10 | Hay contingencia documentada y reintentos; no se probó recuperación de una instalación real y no se impone la revisión desde el escritorio. | Media-baja |
| Experiencia de uso | 2 | 5 | Hay consola y caja, pero no se recorrieron visualmente con usuarios y periféricos en esta ronda. La tipografía en código no coincide con Montserrat solicitada. | Baja |
| Instalación y comercialización | 3 | 5 | Hay ejecutable, licencia, actualizador firmado y TLS local; falta prueba limpia de instalación, actualización y restauración en dispositivo objetivo. | Baja-media |
| **Total** | **66** | **100** | Los bloqueos operativos prevalecen sobre la suma. | **Media** |

## C. Arquitectura y flujo

MINAT es un monolito modular: FastAPI/Uvicorn sirve API y recursos web; SQLAlchemy usa SQLite por defecto; el escritorio inicia servicio y ventana local. La consola contiene runtime React local; caja y otras páginas se distribuyen como recursos web. Los comprobantes se generan y firman localmente, se guardan antes de contactar el servicio SOAP de SUNAT y las tareas de reintento y respaldo viven con el proceso.

```mermaid
flowchart LR
    U[Consola y caja] --> API[FastAPI / Uvicorn]
    API --> DOM[Negocio y tributación]
    DOM --> DB[(SQLite local)]
    DOM --> FS[XML, CDR, certificados y tickets]
    DOM -->|SOAP sobre HTTPS| SUNAT[Servicios SUNAT]
    API --> JOB[Reintentos y respaldos]
    JOB --> DB
    JOB --> FS
    API -. consultas opcionales .-> EXT[Servicios externos]
```

La escritura previa al envío y la reserva atómica de correlativos reducen el riesgo de perder el registro local si se corta la conexión. El servicio tributario sigue siendo síncrono durante la solicitud; una demora externa afecta el tiempo de respuesta de la caja. Los candados añadidos coordinan tareas entre procesos en un mismo equipo, pero no reemplazan un planificador distribuido para varios servidores.

## D. Seguridad

### Controles revisados

- El lanzador de escritorio usa entorno de producción y loopback para la ventana local. Con `MINAT_RED_LOCAL`, abre una puerta HTTPS separada para la LAN con CA propia; publica un certificado para instalar y una huella SHA-256 para verificar.
- El middleware rechaza HTTP desde otra máquina fuera de desarrollo; la documentación interactiva no se publica fuera de desarrollo. La cookie de sesión se marca segura cuando la solicitud remota llega por HTTPS.
- Contraseñas, sesiones, límites de acceso, autorización por negocio, cifrado de secretos y lectura protegida de XML tienen pruebas.
- La base SQLite respaldada se comprime y cifra con una clave derivada de la llave maestra. La llave maestra no se incluye en la copia.

El ensayo TLS de esta revisión usó un directorio, base y certificados temporales; el cliente verificó el certificado contra la CA generada y recibió HTTP 200 en `/api/v1/health`. No se tocó la base instalada ni se conectó a SUNAT.

### Riesgos abiertos

1. **Confianza del proxy:** con `APP_PROXY=true`, `run.py` configura `forwarded_allow_ips="*"`. Si el backend acepta tráfico directo, un cliente puede falsificar cabeceras reenviadas como `X-Forwarded-Proto`. Limitar la confianza a IP/CIDR del proxy y bloquear el acceso directo al backend.
2. **SSRF en actualizaciones:** el administrador puede configurar una URL de origen arbitraria; el servidor la consulta y sigue redirecciones. La firma del manifiesto protege la integridad del paquete, no limita los destinos de red que el servidor visita. Restringir esquema, hosts y direcciones privadas, y controlar redirecciones/egreso.
3. **XML/CDR en el espejo:** la copia de la base está cifrada, pero el espejo de XML y CDR se conserva legible deliberadamente. Contiene información personal y tributaria; proteger ACL y cifrado del destino. El riesgo aumenta si ese destino queda en una carpeta compartida.
4. **Herramientas no instaladas:** no están disponibles `pip-audit`, Bandit ni cobertura de pruebas. `pip check` solo informa coherencia de dependencias, no vulnerabilidades conocidas.

La evaluación toma como referencia [OWASP ASVS](https://asvs.owasp.org/) y [OWASP Top 10](https://owasp.org/www-project-top-ten/), pero no completó una lista formal de controles ni una prueba de penetración.

## E. Integración tributaria

El código incluye factura 01, boleta 03 y nota de crédito 07, firma y empaquetado UBL, respuesta CDR, resumen diario con ticket y consulta, y reintentos. La correlación del CDR ahora valida RUC y referencia; compara tipo/serie/número cuando están disponibles en el XML. La misma validación se utiliza en envío inicial y reintento. Las pruebas nuevas cubren CDR ajeno, identidad incompleta y casos válidos.

El catálogo funcional sigue acotado: no se encontraron nota de débito 08 ni comunicación de baja; el flujo de venta modela contado y el sistema local completo es de restaurante. No debe ofrecerse como cobertura tributaria universal sin ampliar y probar cada caso.

SUNAT publica un plazo de hasta **tres días calendario** desde el día siguiente a la emisión para enviar facturas electrónicas y notas relacionadas ([sistema de emisión de contribuyentes](https://cpe.sunat.gob.pe/sistema_emision/see_contribuyente), [preguntas frecuentes](https://cpe.sunat.gob.pe/informacion_general/preguntas_frecuentes)). El resumen diario de boletas tiene plazo de hasta **siete días calendario** contados desde el día siguiente ([guía oficial](https://orientacion.sunat.gob.pe/04-resumen-diario-boleta-de-venta-electronica)). El código y la documentación incorporan alertas para esos plazos; no se comprobó su operación con un emisor real en esta ronda.

**Prueba externa:** no se enviaron solicitudes BETA ni productivas. Se confirmó que hay tres pruebas marcadas BETA y que pytest las excluye por defecto. No se obtuvo un ticket ni un CDR real en esta reauditoría. Las pruebas locales no sustituyen una integración real. La clasificación como PSE tampoco se deduce de vender software; revisar los requisitos vigentes si MINAT presta servicios de emisión en nombre de terceros ([información oficial de PSE](https://cpe.sunat.gob.pe/aliados/pse)).

## F. Datos, respaldos y migraciones

La ruta `MINAT_RESPALDO_RUTA` está vacía por defecto. Sin ella el bucle de respaldo avisa y no crea copia. La lógica de emisión en producción impide gastar un correlativo nuevo sin ruta de respaldo, pero el ejecutable de escritorio no corre `scripts.revisar_produccion` ni bloquea la apertura por falta de una configuración lista. Por eso la instalación puede parecer abierta aunque no esté preparada para operar. Antes de un piloto se requiere destino separado, copia reciente, llave maestra recuperable y restauración ensayada.

El respaldo protege con cifrado la foto de la base, pero deja XML/CDR legibles. La pérdida de la llave maestra vuelve irrecuperable la foto cifrada. No se revisó el destino de respaldo de un cliente ni se hizo una restauración en otra máquina.

El arranque de escritorio captura errores de `_configurar_entorno` y `_primer_ingreso`, los registra y continúa. Así, un error de migración que la función de migración detectó y revirtió no garantiza que el proceso no prosiga. Además, si el ejecutable no incluye Alembic, `preparar_base` reconcilia tablas/columnas y anota la revisión actual; ese mecanismo no ejecuta migraciones de datos, índices o restricciones que una versión futura requiera. El camino normal de `run.py` sí aborta al fallar la migración. Para el ejecutable, se recomienda fallar cerrado y distribuir migraciones versionadas o un migrador explícito con pruebas de actualización y reversión.

## G. Rendimiento y concurrencia

No se repitió una medición de rendimiento en este commit; los números de la auditoría anterior no se atribuyen al código actual. En la suite actual sí pasó la prueba de emisión simultánea que verifica una sola emisión y un solo correlativo ante solicitudes duplicadas concurrentes. No equivale a una prueba de carga, latencia de SUNAT, impresora o consumo sostenido de CPU/RAM.

Para un despliegue de varios nodos hace falta coordinar tareas programadas y reintentos con un mecanismo distribuido. PostgreSQL y alta disponibilidad no se probaron en esta ronda.

## H. Interfaz y operación

La consola y caja existen y se sirven localmente; React se distribuye en los recursos locales. No se hizo un recorrido visual autenticado ni se probaron caja táctil, impresora, tamaños de pantalla o accesibilidad en un equipo objetivo.

El código de consola usa **Poppins**, aunque la instrucción de diseño previa fue usar **Montserrat** en toda la interfaz. Es una discrepancia visible en el código, no una evaluación de la apariencia renderizada. Conviene resolverla y revisar contraste, tamaños y estados con un cajero antes del piloto.

Los documentos nuevos de alcance y contingencia aclaran lo que MINAT hace, quién atiende pendientes y cómo actuar ante una caída. No se simuló la contingencia con un negocio real.

## I. Instalación y soporte

Hay un ejecutable de escritorio, configuración de activación/licencia, actualización con manifiesto firmado y herramienta de revisión de producción. La función de revisión comprueba respaldo y otros requisitos, pero no está conectada como barrera del flujo de escritorio. No se validó una instalación limpia de Windows, actualización desde cada versión distribuida, firma del ejecutable, antivirus, periféricos ni desinstalación.

La preparación de una instalación real requiere además dueño de soporte, custodia separada de la llave maestra, compatibilidad documentada, respaldo externo y procedimiento de recuperación con el certificado correcto.

## J. Bloqueos antes de un piloto real

1. Configurar un respaldo fuera del equipo, cifrar/proteger el destino y demostrar recuperación en otra ruta o equipo.
2. Hacer que errores de configuración o migración detengan el ejecutable. Validar actualización de bases desde cada versión publicada.
3. Completar flujo BETA autorizado: factura, boleta, resumen/ticket, consulta CDR, observaciones, rechazo y reintento; guardar evidencia anonimizada.
4. Instalar y validar la CA en las tabletas objetivo, verificar huella por canal confiable y comprobar puertos/firewall de la red.
5. Corregir confianza del proxy y limitar la URL de actualizaciones antes de desplegar esas opciones en un servidor accesible.
6. Probar con dueño y cajero operación, impresión, pendientes, vencimientos, pérdida de internet y recuperación.

## K. Plan de corrección priorizado

| Prioridad | Acción | Evidencia de cierre |
|---|---|---|
| P0 | Exigir revisión de preparación y respaldo en el ejecutable de escritorio; no abrir como listo si falta configuración. | Arranque detenido ante respaldo ausente/no escribible; copia separada restaurada con conciliación documentada. |
| P0 | Abortar el inicio ante error de configuración/migración; empaquetar migraciones o implementar versiones de migración explícitas. | Pruebas desde cada esquema distribuido, fallos simulados y restauración íntegra sin continuar el servicio. |
| P0 | Ejecutar integración BETA controlada con credenciales y certificado de prueba. | Tickets/CDR, estados, reintentos y conciliación anonimizados. |
| P1 | Restringir `forwarded_allow_ips` a proxies confiables; impedir acceso directo al backend. | Pruebas de cabeceras falsificadas y de acceso desde proxy/no proxy. |
| P1 | Validar y restringir la URL del actualizador y sus redirecciones/destinos. | Pruebas de localhost, red privada, redirección y hosts permitidos. |
| P1 | Decidir la protección de XML/CDR en respaldo; mantener permisos estrictos si deben quedar legibles. | Ensayo de restauración con confidencialidad y acceso documentados. |
| P1 | Alinear consola con Montserrat solicitada y probar el flujo con operadores/periféricos. | Capturas revisadas y recorrido de tareas en resolución objetivo. |
| P1 | Incorporar escaneo de dependencias y SAST en CI y medir cobertura relevante. | Reportes fechados y remediación de hallazgos importantes. |

## L. Evidencia ejecutada en esta revisión

| Revisión | Resultado |
|---|---|
| Suite pytest local, configuración ordinaria | **923 passed, 1 skipped, 3 deselected**; una advertencia de deprecación de Starlette/httpx. |
| Casos BETA | 3 recolectados pero **no ejecutados**. |
| `ruff check .` | Pasó, sin hallazgos. |
| `ruff format --check app scripts tests` | Pasó: 183 archivos formateados. |
| `pip check` | Sin dependencias rotas. No es un escaneo CVE. |
| TLS en servidor local temporal | HTTPS verificado contra la CA temporal; endpoint de salud devolvió 200. Sin conexión externa. |
| Revisión visual autenticada, carga, PostgreSQL, instalación limpia, restauración de cliente | No ejecutadas. |
| Tráfico SUNAT BETA/producción | Ninguno. |

No se ejecutó `scripts.revisar_produccion` contra la instalación porque inspecciona la configuración y base locales. No se abrieron `.env`, secretos, bases de clientes o certificados reales.

## M. Dictamen final

MINAT está en mejor estado técnico que en la revisión previa: se cerró el principal riesgo de HTTP claro en LAN, mejoró el cotejo de CDR, subió la suite a 923 aprobadas y se probó HTTPS en un entorno temporal. La evidencia respalda desarrollo, simulación y la preparación de una integración BETA supervisada.

**No recomiendo emitir comprobantes reales todavía.** El camino de escritorio puede abrir sin respaldo configurado y continúa después de ciertos errores de preparación; no hay evidencia BETA reproducida en esta ronda ni restauración en equipo objetivo. Resolver esos puntos y reunir evidencia de BETA antes del piloto.

### Registro de hallazgos

| ID | Severidad | Hallazgo | Evidencia | Acción |
|---|---|---|---|---|
| REAUD-01 | **ALTO · preparación** | El respaldo no viene configurado y el escritorio no exige revisión de producción antes de abrir. | `app/core/config.py:185`; `app/core/respaldo.py:651-656`; `scripts/revisar_produccion.py:189-222`; lanzador `despliegue/escritorio_app.py`. | Configurar destino externo y restauración; hacer la preparación condición de inicio/listo. |
| REAUD-02 | **MEDIO · integridad operativa** | El escritorio traga errores de migración; el migrador sin Alembic reconcilia esquema y puede anotar la revisión sin migración de datos explícita. | `despliegue/escritorio_app.py:417-424`; `app/core/migracion.py:41, 66-80, 99-136`. | Fallar cerrado y versionar migraciones del ejecutable. |
| REAUD-03 | **MEDIO · configuración** | `APP_PROXY=true` confía en cabeceras reenviadas de cualquier IP. | `run.py:76-81`; el código instalado de Uvicorn acepta `*` como cualquier origen confiable. | Configurar IP/CIDR del proxy y bloquear tráfico directo al servicio. |
| REAUD-04 | **MEDIO · SSRF condicionado** | La URL de actualización se puede configurar con un destino arbitrario y se siguen redirecciones. Requiere acceso administrativo, lo que limita la exposición. | `app/api/routes/maestro.py:1223-1268`; `app/core/actualizacion.py:162-173`; riesgo reconocido en `docs/SEGURIDAD.md`. | Permitir solo destinos confiables; bloquear redes privadas/locales y redirecciones peligrosas. |
| REAUD-05 | **MEDIO · confidencialidad** | La base se cifra, pero el espejo de XML/CDR no. | `app/core/respaldo.py:430-457`; `docs/SEGURIDAD.md:82-91`. | Proteger el destino con ACL/cifrado o cifrar el espejo; documentar recuperación. |
| REAUD-06 | **ALTO · evidencia pendiente** | No se validó la integración BETA del commit actual ni se probó con emisor real. | 3 pruebas BETA excluidas; no hubo tráfico SUNAT en esta ronda. | Completar BETA autorizada antes de planear producción. |
| REAUD-07 | **BAJO** | Consola declara Poppins pese a la solicitud previa de Montserrat; no hubo revisión visual autenticada. | `app/web/consola/index.html`. | Alinear tipografía y hacer revisión visual con operadores. |
| REAUD-08 | **BAJO · evidencia** | No se midieron carga actual, cobertura, CVE ni SAST; herramientas de auditoría no están instaladas. | Suite local, Ruff y `pip check`; `pip-audit`, Bandit y coverage ausentes. | Incorporar escaneo y medición en CI antes de ampliar el despliegue. |

**Vulnerabilidades críticas identificadas:** 0 en esta revisión estática.
**Vulnerabilidades altas confirmadas:** 0.
**Bloqueos operativos altos:** respaldo/preparación del escritorio e integración BETA pendiente.
**Limitación:** el recuento no equivale a un pentest, análisis CVE completo ni certificación.

## N. Respuesta de MINAT a la reauditoría

**Fecha:** 28 de octubre de 2026. Esta sección la agrega el equipo de MINAT; el texto de arriba queda como lo entregó el auditor. **No es una reevaluación:** el índice y el dictamen los vuelve a dar quien audita. Dice qué se corrigió, con qué evidencia y qué sigue abierto.

| ID | Qué se hizo | Evidencia | Estado |
|---|---|---|---|
| REAUD-01 | En producción, MINAT no arranca sin llave maestra, sin respaldo configurado y escribible, sin fotos automáticas o con la carpeta del respaldo abierta a otros (`app/core/preparacion.py`). Vale para `run.py` y para el `.exe`, que en vez de la consola muestra qué falta y cómo se arregla. La revisión completa corre en cada arranque del `.exe` y queda en `MINAT-datos/REVISION.txt` | `tests/test_preparacion.py` | Corregido. Falta restaurar en otra PC con el `.exe` |
| REAUD-02 | El `.exe` falla cerrado ante un error de configuración o de migración. Trae Alembic y las migraciones. Una base anotada en una revisión vieja sube con Alembic o MINAT no arranca; una sin revisión se completa con `crear_tablas` solo si todas las migraciones están clasificadas a mano como de esquema (`SOLO_ESQUEMA` en `app/core/migracion.py`); una sin clasificar cuenta como que mueve datos, y una prueba no deja pasar ninguna sin anotar en `HISTORIA` ni sin clasificar. Una revisión desconocida no se toca. `MINAT.exe --preparar-base` es el migrador explícito, sin ventana | `tests/test_migracion_asistida.py`: la base sube desde cada una de las 10 revisiones anteriores, anotada o no. Con el `.exe` construido: una base en la 0008 llegó a la 0011 con Alembic conservando sus datos, y una revisión desconocida se negó sin tocar la base | Corregido |
| REAUD-03 | Las cabeceras del proxy se creen solo desde `APP_PROXY_IPS` (por defecto `127.0.0.1`); `revisar_produccion` marca GRAVE un `*` | `tests/test_red_segura.py`: con el middleware de uvicorn, un cliente directo que manda `X-Forwarded-Proto: https` recibe 403 | Corregido |
| REAUD-04 | Cada pedido del actualizador, redirecciones incluidas, pasa por una regla: nunca a este equipo ni a direcciones internas (169.254.x, multicast), hacia internet solo por HTTPS, y la red del local o Tailscale solo en beta o si el `.env` lo permite. Se mira a qué IP resuelve el nombre. La consola rechaza una fuente que no pase | `tests/test_destinos_de_actualizacion.py`, incluida una redirección hacia 169.254.169.254 que se corta antes de salir | Corregido |
| REAUD-05 | El espejo de XML y CDR sigue sin cifrar, por decisión: son los comprobantes que hay obligación de conservar, y cifrarlos con la llave maestra los perdería junto con ella. Lo protege la carpeta: `scripts.proteger_respaldo` deja entrar solo al dueño, a quien corre MINAT, al sistema y a los administradores, sin tocar las reglas que niegan; `revisar_produccion` y la barrera de producción lo controlan. En la PC del desarrollo, la carpeta de OneDrive dejaba leer a un grupo creado por otra herramienta (`CodexSandboxUsers`): se cerró | `tests/test_preparacion.py`, sobre una carpeta de verdad | Corregido por permisos, la vía que el informe propone. Cifrar el espejo queda como decisión del dueño |
| REAUD-06 | Pruebas en SUNAT beta con el código de esta ronda: boleta, factura, nota de crédito y resumen diario con su ticket, aceptados (código 0); las cuatro constancias pasaron la comprobación estricta de identidad. El rechazo, las observaciones y el reintento están probados en la suite contra constancias armadas con el formato de SUNAT, no contra beta | `docs/SUNAT_BETA_PRUEBAS.md`, corrida del 28/10/2026 a las 08:37 | Parcial: lo que se emite, aceptado en beta. Faltan el emisor real, y un rechazo y una observación de beta |
| REAUD-07 | Poppins y la paleta azul son la identidad que aprobó el dueño el 28/10. La "instrucción previa" era `DESIGN.md`, que ahora describe la marca vigente y dice que la caja y el central todavía no la tienen | `DESIGN.md` | Tipografía resuelta. La revisión con quienes usan la caja queda para el piloto |
| REAUD-08 | `pip-audit`, `bandit` y `pytest-cov` son del proyecto; `python -m scripts.auditar` los corre con la suite y deja un informe con fecha. Cuenta como producción todo lo que viaja a un local, también la ventana del `.exe` (`pywebview`), que está en `requirements-dev.txt`. El mismo análisis corre en cada subida a GitHub (`.github/workflows/calidad.yml`, que no corrió todavía: el repositorio no se subió). La carga se mide con `python -m scripts.medir_carga` | `docs/analisis/analisis-2026-10-28.md`: 992 pruebas aprobadas (1 omitida y las 3 de beta fuera), cobertura de `app/` 92 %, bandit 0 altos y 0 medios, ningún aviso en los paquetes que viajan a un local (los de `pillow` y `filelock` son solo de desarrollo). `docs/analisis/carga-2026-10-28.md` | Corregido. Falta que corra en GitHub |

**Restauración con el código actual.** Ensayo sobre los datos reales del desarrollo, el 28/10/2026: la foto salió cifrada (`.db.gz.cifrado`), se abrió con la llave maestra, se restauró en una carpeta aparte, MINAT arrancó ahí en otro proceso (`/` y `/health` 200) y la comparación byte a byte fue fiel. Evidencia en `data/archivo/ensayos/restauracion-20261028-083821.json`, sin secretos.

**Carga con el código actual.** MINAT con uvicorn por TCP en 127.0.0.1, sobre una base y un almacén temporales que se borran al terminar, un negocio de prueba con certificado autofirmado y SUNAT simulada, que no sale a la red. Cada petición emite y firma una boleta distinta. De 1 a 20 cajas emitiendo en el mismo instante, 3 rondas por nivel, no hubo errores; con 20 a la vez la mediana fue 618 ms y el p95, 1100 ms. Cinco cajas emitiendo sin pausa durante 60 s sacaron 1369 boletas sin errores, con la memoria del servidor entre 87 y 103 MB y sin crecer al final. Las 1487 boletas quedaron registradas y aceptadas, sin números repetidos ni saltos. La más lenta tardó 4595 ms, y no fue por esperar el candado de SQLite: con esa espera recortada a 500 ms tampoco hubo errores. No incluye lo que tarda SUNAT de verdad, la impresora ni la red del local. La medición nunca abre la base real: prepara el negocio y corre el servidor en procesos aparte, sin el `.env` ni las variables de MINAT de quien la corre (`tests/test_medir_carga.py`).

**Lo que falló en esta ronda.** La primera corrida completa de `scripts.auditar` terminó con error y su informe decía "984 passed": leía el resumen de pytest desde "passed", y la falla, que va delante, no llegaba al informe. Se corrigió: ahora copia la línea entera y nombra las pruebas que fallan (`tests/test_auditar.py`). Esa salida se perdió, así que no se sabe con certeza qué prueba falló. La candidata es una del turno de las tareas de fondo, que esperaba que Windows soltara el candado de un proceso muerto en el mismo instante en que termina: medido, 4 de cada 40 veces lo suelta hasta 16 ms después. MINAT ya lo toma en la ronda siguiente; la prueba ahora espera de la misma forma. Las corridas que siguieron pasaron completas.

### Lo que sigue abierto

1. El emisor real: beta con el certificado y el RUC del negocio piloto, y después el primer comprobante real, con autorización expresa. En esa misma corrida, lo que pide el punto J.3 y beta todavía no mostró: un rechazo, una observación y un reintento con respuestas de SUNAT, no armadas.
2. Restaurar en otra PC con el `.exe` y la llave maestra guardada aparte.
3. La autoridad local instalada en las tablets reales y el recorrido con la cajera (impresora, pérdida de internet), que es también la revisión visual que pide REAUD-07.
4. Pasar la caja y el central a la marca nueva.
5. Que el análisis corra en GitHub; hasta hoy corrió solo en la PC del desarrollo.
6. `pillow` y `filelock`, que son solo de desarrollo, con sus avisos hasta pasar a Python 3.11 o superior.
7. Una prueba de penetración y la consulta tributaria sobre la figura de PSE.
