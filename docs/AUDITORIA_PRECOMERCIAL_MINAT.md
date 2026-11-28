# Auditoría precomercial de MINAT

| | |
|---|---|
| Fecha | 28 de octubre de 2026 |
| Versión evaluada | 0.9.0 (`pyproject.toml`, `app/core/config.py`, `despliegue/minat_instalador.iss`) y el ejecutable del piloto `dist/piloto-0.9.0/MINAT.exe` (SHA-256 que empieza en `74C5962B31845392`) |
| Rama y commit | `minat-1.0` / `94add65828e76ecb72e3ca5df25ffb0722df3c57`, 21 commits por delante de `origin/main`, sin subir |
| Equipo de las mediciones | Windows 11 Home, Python 3.13.0, 16 procesadores lógicos |
| Dictamen | **APTO SOLO PARA PILOTO SIMULADO** |
| Índice de preparación | **71/100** (70.8), confianza media. Si todo lo NO VERIFICADO saliera bien, el techo sin escribir código es 82 |
| Bloqueadores del piloto real | 7 (sección J) |

**Conflicto de interés.** Esta auditoría la hizo el mismo asistente (Claude) que escribió buena parte del código reciente de MINAT, incluidos los commits `57b8eaf` y `94add65`. Para compensarlo, cada afirmación lleva comando, archivo y línea; lo que no se ejecutó se marca NO VERIFICADO y vale 0 puntos. Antes de producción general conviene igual una revisión independiente.

Este informe reemplaza al anterior del mismo nombre. Las versiones previas están en git: `380c3b4` (auditoría precomercial) y `a553ca2` (reauditoría, 66/100 con su propia rúbrica; los puntajes no se comparan uno a uno).

## Respuesta: lo corregido después de la auditoría (28/10, versión 0.9.1)

Sin commit todavía. Suite: 1079 aprobadas, 0 fallidas (26 pruebas nuevas). El `.exe` `dist/piloto-0.9.1/MINAT.exe` se reconstruyó y se probó: migra de la 0011 a la 0014 con sus 22 comprobantes, restaura el respaldo real y protege la carpeta.

| Hallazgo | Qué se hizo | Prueba |
|---|---|---|
| AUD-01 | El POS se empaqueta con filtro: sin `.git`, archivos ocultos, `emulador/`, `servir.py`, `arrancar.bat`, `README.md` ni `.sql`. `/local` responde 404 a toda ruta con un tramo que empieza con punto, aunque la carpeta exista en el disco | `tests/test_local_sin_ocultos.py`; el `.exe` nuevo trae 28 archivos de interfaz y 0 ocultos (antes 457, 415 de `.git`) |
| AUD-03 | Una sola vía: la boleta aceptada sola no entra al resumen; el resumen lleva solo las pendientes. Un resumen aceptado deja sus boletas aceptadas, y el reintento no reenvía las que ya viajan en un resumen. Alertas, parte al central y `revisar_produccion` usan el mismo criterio | `tests/test_boletas_una_sola_via.py`, `tests/test_resumen_del_dia.py` |
| AUD-04 | Tasa programada por negocio (`tasa_igv_programada`, `tasa_igv_desde`, migración 0014): rige sola desde su fecha. La consola ofrece "15% en 2027" y muestra lo programado; alerta 7 días antes; ayuda de la API corregida | `tests/test_tasa_programada.py`; captura de la consola |
| AUD-06 | Cabeceras en toda respuesta: `frame-ancestors 'self'`, `object-src 'none'`, `base-uri` y `form-action 'self'`, `X-Frame-Options`, `nosniff`, `Referrer-Policy`, y HSTS por HTTPS. La CSP no limita scripts: la consola los usa en línea | `tests/test_local_sin_ocultos.py` |
| AUD-07 | En producción, las cuentas de MINAT que administran no ven el panel sin segundo factor; al local no se le exige | `tests/test_dos_pasos_obligatorio.py` |
| AUD-08 | Boleta de más de S/ 700 sin documento: 422 con mensaje claro. De paso, la emisión calcula entero antes de reservar el número, así ningún rechazo previo gasta un correlativo | `tests/test_boleta_sobre_700.py` |

Siguen abiertos y no son de código: AUD-02 (cifrar con una frase que elija el dueño y sacar de OneDrive la llave de firma), rotar la llave de Supabase, AUD-05 (BETA con el emisor real), AUD-10 (restaurar en otra PC), AUD-12 (PSE, términos, soporte), la decisión del contador sobre la tasa y, si cobran bolsas, AUD-13 (ICBPER).

## Cómo se hizo

Niveles de evidencia usados en todo el informe:

- **E**: ejecutado durante esta auditoría. El comando y su salida están en el Anexo 2.
- **D**: ejecutado antes y documentado, con evidencia que esta auditoría revisó (constancias de SUNAT guardadas, archivos de ensayo).
- **C**: revisión de código, sin ejecución.
- **NV**: NO VERIFICADO. Vale 0 en el índice.

Lo que no se hizo, por las reglas del encargo: ningún envío a SUNAT BETA ni a producción (de BETA solo se pidió el WSDL: respondió 200 en 0.458 s); ninguna base real modificada (las consultas a `data/minat.db` fueron en modo solo lectura); ninguna prueba de carga contra servicios externos; ningún secreto impreso; ningún cambio al producto.

Archivos que esta auditoría escribió: este informe; `docs/analisis/analisis-2026-10-28.md` y `docs/analisis/carga-2026-10-28.md`, que regeneran `scripts.auditar` y `scripts.medir_carga`; y la evidencia del ensayo de restauración en `data/archivo/ensayos/restauracion-20261028-182446.json`. Las pruebas aisladas y las capturas quedaron fuera del repositorio.

## A. Resumen ejecutivo

**MINAT no está listo hoy para instalarse en el negocio y emitir comprobantes reales. Sí está listo para el paso anterior: el piloto simulado.** Eso es una instalación aparte, con SUNAT BETA, el RUC y el certificado reales del negocio, y la cajera haciendo el simulacro de `docs/PILOTO.md`.

Para llegar al piloto real supervisado faltan pocas cosas, y casi todas son baratas. Dos son de fondo tributario y no se resuelven solo con código: qué tasa de IGV le corresponde al negocio (que además cambia el 1/1/2027) y cómo informar las boletas, que hoy MINAT informa dos veces.

**Lo que está bien, con evidencia:**

- El motor tributario es sólido en laboratorio (E): 1053 pruebas aprobadas, 0 fallidas, 93% de cobertura de `app/`. El XML de factura y boleta valida contra el XSD oficial y la firma XAdES-BES se verifica.
- Los correlativos aguantan cajas simultáneas (E). Con 1, 3, 5, 10 y 20 cajas a la vez, y 60 s sostenidos con 5, quedaron registradas 1407 de 1407 boletas, sin números repetidos ni saltos y con 0 errores.
- SUNAT BETA aceptó boleta, factura, nota de crédito y resumen (D), el 28/10 a las 08:37. El código que produce XML, firma, ZIP y resumen no cambió desde entonces.
- La restauración funciona (E). El ensayo de hoy reconstruyó desde el respaldo cifrado una copia fiel: 22 XML, 23 constancias y 2 certificados idénticos byte a byte.
- Producción está bloqueada por defecto con doble candado, y la base anota en qué ambiente emite (E).
- Las dependencias no tienen avisos (81 paquetes) y bandit no reporta hallazgos medios ni altos (E).

**Lo que impide el piloto real hoy** (detalle en la sección J):

1. El `.exe` del piloto lleva dentro la carpeta `.git` del POS (415 archivos) y la sirve sin autenticación en `/local/.git/...`. Ese historial menciona la llave de Supabase (AUD-01, ALTA).
2. MINAT informa cada boleta dos veces: sola y otra vez en el resumen diario. La norma plantea una vía u otra. Además se reprodujo un estado falso: una boleta informada por un resumen aceptado puede terminar marcada como "rechazada" (AUD-03, ALTA).
3. La tasa de IGV del negocio está sin determinar. Un restaurante MYPE que califica emite con 10.5% en 2026 y 15% desde el 1/1/2027; MINAT solo ofrece 18% y 10.5%, y el cambio es manual (AUD-04).
4. Falta la validación con el emisor real: RUC, certificado y usuario SOL del negocio en BETA, más un rechazo y una observación provocados (AUD-05).
5. La llave que firma licencias y actualizaciones está sin cifrar en una carpeta sincronizada con OneDrive (AUD-02, ALTA).
6. No se exige el documento del cliente en boletas de más de S/ 700 (AUD-08).
7. Faltan pendientes no técnicos: respuesta escrita sobre PSE, términos del piloto firmados, tabla de soporte llena, simulacro con la cajera y restauración en otra PC (AUD-10, AUD-12).

| Nivel de madurez | Estado | Por qué |
|---|---|---|
| 1. Funcionamiento en laboratorio | **Sí** | E: suite, carga, restauración, E2E de dos navegadores |
| 2. Funcionamiento con SUNAT BETA | **Sí, con el RUC de prueba** | D: corrida del 28/10 08:37 con constancias archivadas. Con el emisor real: NV |
| 3. Piloto real supervisado | **No todavía** | Bloqueadores J1 a J7 |
| 4. Producción comercial general | **No** | Además: CI que nunca corrió, instalador sin construir, `.exe` sin firma de código, sin recuperación de cuentas, sin cabeceras de seguridad, envío SOAP dentro de la venta |
| 5. SaaS multiempresa escalable | **No** | Un nodo con SQLite por local; PostgreSQL central sin probar; custodia de certificados de terceros; la pregunta de PSE |

## B. Índice de preparación

### B.1 Resultado

| Área | Peso | Puntos | Perdidos por NV | Perdidos por defecto o ausencia | Confianza |
|---|---:|---:|---:|---:|---|
| Cumplimiento e integración SUNAT | 25 | 18.5 | 2.0 | 4.5 | Media |
| Seguridad | 20 | 12.5 | 0 | 7.5 | Media-alta |
| Integridad de datos y recuperación | 15 | 13.0 | 2.0 | 0 | Alta |
| Arquitectura y mantenibilidad | 10 | 6.5 | 0.5 | 3.0 | Alta |
| Pruebas y calidad | 10 | 8.0 | 1.0 | 1.0 | Alta |
| Continuidad operativa | 10 | 7.3 | 2.7 | 0 | Media |
| Experiencia de usuario | 5 | 2.5 | 2.0 | 0.5 | Baja |
| Instalación, soporte y comercialización | 5 | 2.5 | 1.25 | 1.25 | Media |
| **Total** | **100** | **70.8** | **11.45** | **17.75** | **Media** |

### B.2 Cómo se puntúa

- Cada área se divide en criterios con puntaje propio. Un criterio vale completo solo con evidencia E o D. Vale parcial cuando hay un defecto parcial o solo revisión de código, y 0 si falta o es NV.
- **Lo NO VERIFICADO vale 0, no "probablemente bien".** La columna "Perdidos por NV" muestra cuánto pesa. Si todo lo NV resultara bien, el índice subiría a 82; para pasar de ahí hay que corregir defectos.
- Las funciones que solo aparecen en documentación no suman. Sí sumó la evidencia de BETA del 28/10, porque esta auditoría revisó sus constancias archivadas y comprobó que el código del XML no cambió desde entonces.
- Es un índice definido por esta auditoría: no es una probabilidad de éxito ni una certificación. MINAT no está certificado ni homologado por SUNAT; para el SEE-Del Contribuyente la homologación se eliminó en 2017 (RS 287-2017/SUNAT, según la fuente del Anexo 3).

### B.3 Desglose por área

**SUNAT (18.5 de 25)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Cálculo de IGV, afectaciones y redondeo con `Decimal` | 3 | 3 | Suite (1053 aprobadas), `app/tributacion/domain/money.py` | E |
| 2 | XML UBL 2.1 de factura y boleta contra el XSD oficial | 2 | 2 | `tests/test_xsd_oficial.py` (9 casos) dentro de la suite | E |
| 3 | XSD local de nota de crédito y resumen | 1 | 0 | En `schemas/ubl21/maindoc/` solo está `UBL-Invoice-2.1.xsd` | Ausente (AUD-14) |
| 4 | Firma XAdES-BES, verificación y ZIP | 2 | 2 | Suite; 800 firmas y verificaciones en la medición por etapa; BETA las aceptó | E, D |
| 5 | Correlativos sin repetir ni saltar con cajas simultáneas | 3 | 3 | `medir_carga`: 1407 de 1407, 0 repetidos, serie corrida | E |
| 6 | Lectura de CDR, rechazos y observaciones | 2 | 1.5 | Suite con constancias armadas; un rechazo real de BETA (2033, agosto) | E; rechazo y observación de BETA con el código actual: NV |
| 7 | Reintentos y estados sin falsos aceptados | 2 | 1.5 | Suite; registro antes de enviar (`emision.py:512-540`) | E; `getStatusCdr` de producción: NV |
| 8 | Vía de informe de boletas (sola o resumen) | 2 | 1 | BETA acepta el doble informe (D); estado falso reproducido (E) | Defecto (AUD-03); producción NV |
| 9 | Tasa de IGV según el régimen, y su cambio en el tiempo | 2 | 1 | Tasa por negocio y auditada; sin 15% ni vigencia por fecha | C (AUD-04) |
| 10 | Documento del adquirente sobre S/ 700, e ICBPER | 1 | 0 | Ninguna de las dos existe | Ausente (AUD-08, AUD-13) |
| 11 | Nota de débito y comunicación de baja | 1 | 0.5 | La nota de crédito tipo 01 anula (BETA 28/10); ND y baja no existen | Parcial (AUD-15) |
| 12 | Plazos, verificados contra la norma, y sus alertas | 1 | 1 | RS 000003-2023 (factura, 3 días); `consultas.py:35,45` | E |
| 13 | Separación BETA y producción | 2 | 2 | `tests/test_ambiente.py`, doble candado, `revisar_produccion` | E |
| 14 | Validación con el emisor real y consulta en producción | 1 | 0 | No hecha | NV (AUD-05) |

**Seguridad (12.5 de 20)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Contraseñas, bloqueo y sesiones | 3 | 3 | scrypt con sal (`usuarios.py:14, 279-293`); 5 intentos y 15 min (`:81-82`); cookie `httpOnly`, `SameSite=Strict`, `Secure` fuera de desarrollo, 8 h de inactividad y 7 días de máximo (`sesion.py:111-120`, `usuarios.py:78-79`) | C, E (suite) |
| 2 | Segundo factor en cuentas privilegiadas | 2 | 1 | TOTP con anti-reutilización, pero opcional (`usuarios.py:190, 498`) | C (AUD-07) |
| 3 | Recuperación de cuenta | 1 | 0 | No existe | Ausente (AUD-16) |
| 4 | Autorización y aislamiento por RUC | 3 | 3 | Pruebas de accesos que aprueban (`test_accesos_y_llaves.py`, `test_salon.py`, `test_ciclo_resumen.py` "un negocio no cierra el ticket de otro"); la tasa la cambia solo MINAT (`maestro.py:322-327`) | E |
| 5 | Secretos: cifrado en reposo, git y logs | 3 | 2 | "Secretos en la base: cifrados" (`revisar_produccion`); 0 archivos `.pem`, `.pfx`, `.key` versionados; ningún log con secretos. Resta la llave de firma | E (AUD-02) |
| 6 | Exposición de archivos del producto | 3 | 0 | `/local/.git/HEAD` y `/local/.git/config` responden 200 | E (AUD-01) |
| 7 | Inyección, XXE, SSRF, CORS y validación | 2 | 2 | bandit 0 medios y 0 altos; `xml_seguro.py:28-30`; `actualizacion.py:86`; CORS sin credenciales (`main.py:38-59`); Pydantic `extra="forbid"` | E, C |
| 8 | Cabeceras, CSP, límite general de peticiones, separación consola/POS | 1 | 0 | Ninguna cabecera de seguridad en `app/`; consola y POS en el mismo origen | C (AUD-06, AUD-17) |
| 9 | Dependencias | 1 | 1 | pip-audit: 0 avisos en 81 paquetes | E |
| 10 | Actualizaciones firmadas y custodia de su llave | 1 | 0.5 | Verificación de firma con pruebas; llave mal custodiada | E, C (AUD-02) |

**Integridad de datos y recuperación (13 de 15)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Claves foráneas, únicas, WAL y transacciones | 3 | 3 | `database.py:47-48` (`foreign_keys=ON`, WAL); restricciones en modelos y migraciones; carga sin duplicados | E, C |
| 2 | El registro se escribe antes de hablar con SUNAT | 2 | 2 | `emision.py:512-536`; suite | E |
| 3 | Concurrencia | 2 | 2 | `medir_carga` | E |
| 4 | Respaldo automático cifrado | 2 | 2 | `revisar_produccion`: foto de las 18:05, cifrada, carpeta solo para el dueño, MINAT y el sistema | E |
| 5 | Restauración probada | 3 | 2 | Ensayo fiel de las 18:24, en esta misma PC | E; en otra PC: NV |
| 6 | Integridad verificable de XML y CDR | 1 | 1 | `verificar_integridad` detectó los dos reemplazos conocidos | E |
| 7 | Migraciones reversibles y copia previa | 1 | 1 | 13 migraciones, todas con `downgrade`; copia `antes-de-actualizar-*.db` | C |
| 8 | Disco lleno, corrupción de SQLite y corte de energía | 1 | 0 | No se simuló (las reglas prohíben corromper bases reales y no se armó una copia aislada) | NV |

**Arquitectura y mantenibilidad (6.5 de 10)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Separación de capas | 2 | 2 | Los 14 archivos de `app/tributacion/domain` no importan base ni HTTP | E |
| 2 | Monolito adecuado para un local | 2 | 2 | Carga; un proceso, una base, sin servicios externos obligatorios | E, C |
| 3 | Envío a SUNAT fuera del camino de la venta | 2 | 1 | La bandeja persistente existe (pendiente + reintento), pero la venta espera a SUNAT hasta 20 s | C (AUD-09) |
| 4 | Puntos únicos de falla | 2 | 1 | La PC de caja concentra todo; el respaldo y la contingencia están escritos | C |
| 5 | Preparación multiempresa y SaaS | 2 | 0.5 | `app/central` recibe partes; PostgreSQL sin probar | C; PostgreSQL NV |

**Pruebas y calidad (8 de 10)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Suite automatizada | 3 | 3 | 1053 aprobadas, 1 omitida, 3 deseleccionadas (las de BETA en vivo), 0 fallidas | E |
| 2 | Cobertura | 2 | 2 | 93% de `app/` | E |
| 3 | Análisis estático y dependencias | 1 | 1 | bandit y pip-audit | E |
| 4 | E2E con navegador real | 1 | 1 | Dos contextos de Edge sincronizando por MINAT, 18:39: todo bien | E |
| 5 | Pruebas contra SUNAT BETA | 2 | 1 | Corrida del 28/10 08:37 con constancias archivadas. En esta auditoría no se envió nada (sin autorización). Faltan rechazo y observación | D; resto NV |
| 6 | Integración continua | 1 | 0 | `gh run list` vacío; el workflow no está en `origin/main` | Ausente (AUD-11) |

**Continuidad operativa (7.3 de 10).** Los 13 escenarios de la sección F.2 valen 1 si el comportamiento está probado (E o D), 0.5 si está diseñado pero sin ejecutar y 0 si falta. Suman 9.5 de 13, que en escala de 10 da 7.3. Todo lo perdido son medios puntos por cosas no ejecutadas.

**Experiencia de usuario (2.5 de 5)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Consola: entrada, alertas y lenguaje | 1.5 | 1 | Captura real de la entrada; sin título de página ni recuperación de contraseña | E (AUD-19) |
| 2 | Flujo de venta de la cajera | 2 | 1 | E2E funcional y manejo del 502 en `minat.js:290-297`; el recorrido visual de una venta no se hizo y no hubo prueba con la cajera | E, C; resto NV |
| 3 | Pantallas táctiles y celular | 0.5 | 0.5 | Captura del mozo a 412 px: se adapta | E |
| 4 | Impresión de tickets | 1 | 0 | No probada con la impresora del negocio | NV |

**Instalación, soporte y comercialización (2.5 de 5)**

| # | Criterio | Máx. | Puntos | Evidencia | Estado |
|---|---|---:|---:|---|---|
| 1 | Ejecutable probado | 1.5 | 1 | `.exe` 0.9.0 probado hoy en esta PC (migrar, restaurar, proteger) | D; en otra PC: NV |
| 2 | Instalador y desinstalación | 0.5 | 0 | El `.iss` existe pero no se construyó | Ausente (AUD-11) |
| 3 | Licencias, activación y vencimientos | 1 | 1 | `test_licencia.py`, `test_activacion.py` | E |
| 4 | Actualizaciones firmadas con vuelta atrás | 1 | 0.5 | Firma verificada y `MINAT-anterior.exe`; llave mal custodiada; actualización real de punta a punta sin hacer | E, C; resto NV |
| 5 | Marco legal y soporte | 1 | 0 | Respuesta sobre PSE pendiente (NV); contrato sin firmar y tabla de soporte en "(completar)" | AUD-12 |

### B.4 Reglas de bloqueo

| Regla | ¿Aplica? | Por qué |
|---|---|---|
| Vulnerabilidad crítica explotable sin mitigación bloquea producción | No | No hay CRÍTICAS confirmadas. AUD-01 es ALTA: para explotarla hay que estar en la red del local |
| Riesgo comprobado de pérdida o duplicación de comprobantes bloquea producción | **Sí, para producción** | MINAT informa dos veces la misma boleta (E) y puede dejar como "rechazada" una boleta ya informada (E). La respuesta real de SUNAT es NV, pero el comportamiento de MINAT está demostrado |
| Imposibilidad de recuperar ventas y comprobantes bloquea producción | No | Restauración fiel verificada (en esta PC) |
| Fallos graves de aislamiento bloquean producción multiempresa | No encontrados | Las pruebas de acceso por RUC aprueban. No hubo prueba de intrusión manual |
| Ausencia de validación de los flujos tributarios aplicables bloquea el piloto real | **Sí** | Falta el emisor real en BETA, la vía de informe de boletas y la tasa de IGV del negocio |
| Falta de procedimientos de contingencia bloquea el despliegue sin supervisión | **En parte** | `docs/CONTINGENCIA.md` y `docs/PILOTO.md` existen, pero el simulacro con la cajera no se hizo y el soporte no tiene nombres |

## C. Arquitectura real

### C.1 Qué es

Un **monolito modular cliente-servidor instalado en la PC de caja**. Un solo proceso, `MINAT.exe` (PyInstaller más pywebview), levanta uvicorn con FastAPI y atiende cuatro cosas:

- la consola (`/consola/`);
- la API (`/api/v1/...`);
- el POS del negocio como archivos estáticos en `/local` (`app/main.py:157-176`);
- tareas de fondo en hilos del mismo proceso: reintento cada 5 min, foto del respaldo cada 60 min y parte al central cada 10 min (`app/core/config.py:173-200`).

La base es SQLite con WAL y claves foráneas (`app/core/database.py:47-48`); los XML y las constancias van en archivos (`storage/`).

Módulos con separación real:

- `app/tributacion/domain`: cálculo puro con Pydantic y `Decimal`, sin base ni HTTP.
- `app/tributacion/sunat`: XML, firma, ZIP, SOAP y lectura de CDR.
- `app/negocios`: persistencia y reglas del negocio.
- `app/api/routes`: HTTP.
- `app/core`: configuración, usuarios, respaldo, migración, licencias y actualización.
- `app/central`: el parte al central.

### C.2 Respuestas

| Pregunta | Respuesta | Evidencia |
|---|---|---|
| ¿Cómo se comunican POS, API, base y SUNAT? | Las tablets entran por HTTPS 8443 con CA propia y `Authorization: Equipo <llave>` para el salón. La caja usa la llave del negocio (`Bearer minat_...`) y la consola, una cookie de sesión. La API usa SQLite y archivos. Con SUNAT habla SOAP por httpx, **de forma síncrona dentro de la petición de emisión** (espera máxima de 20 s) | `config.py:41, 49`; `emision.py:540`; `salon.py`; `dependencias.py` |
| ¿Dónde se ejecutan las tareas críticas? | La emisión, en el hilo de la petición (pool de 200). Reintento, respaldo y parte, en hilos de fondo del mismo proceso | `config.py:41, 173-200` |
| ¿Qué depende de internet? | Envío a SUNAT, consulta de tickets, sincronización de OneDrive, actualizaciones, central y consultas de RUC, DNI y tipo de cambio | `config.py` |
| ¿Funciona sin internet? | Sí para vender: la boleta queda pendiente y se reenvía sola. Las tablets siguen sincronizando por la red local | Suite; E2E |
| ¿Qué pasa si el servidor se detiene? | Se detiene todo lo que pasa por MINAT. Lo confirmado en la base sobrevive. El POS encola en el navegador lo que no pudo mandar y lo reenvía con la misma referencia | `minat.js:242, 304` (C); comportamiento real con la PC apagada: NV |
| ¿Y si Windows se reinicia? | Igual que lo anterior. El arranque automático depende del instalador, que no se construyó | NV |
| ¿Varias cajas a la vez? | Sí: hasta 20 simultáneas sin errores; 21.5 boletas/s sostenidas con SUNAT simulada | `medir_carga` (E) |
| ¿Varias sucursales? | El POS maneja "sedes" dentro de una misma instalación. Una sucursal en otra dirección necesitaría su propia instalación, porque la red 8443 es local, y el central para verlas juntas | C; NV |
| ¿Sirve para venderse como producto? | Para locales independientes con soporte, sí, como software instalado. Para SaaS, no sin cambios (C.5) | |

### C.3 Puntos únicos de falla

1. **La PC de caja**: servidor, base, POS y respaldo salen de ahí.
2. **El disco de esa PC**: lo mitiga la foto horaria cifrada más el espejo de XML y CDR. En el peor caso se pierde hasta 60 min de registros de la base; los XML firmados están en el espejo.
3. **La llave maestra de cada instalación**: sin ella el respaldo no abre.
4. **La llave de firma de MINAT**: de ella dependen licencias, activaciones y actualizaciones (AUD-02).
5. **La persona que opera MINAT**: activa, emite licencias, da de alta negocios y cambia la tasa. El local no puede hacer nada de eso solo.

### C.4 Diagrama de la arquitectura real

```mermaid<br/>flowchart LR<br/>  subgraph PC["PC de caja - MINAT.exe (un proceso)"]<br/>    V["Ventana pywebview\n/consola"]<br/>    API["FastAPI + uvicorn\n127.0.0.1:8000"]<br/>    RED["HTTPS 8443\nCA propia del local"]<br/>    POS["POS del negocio\nestatico en /local"]<br/>    HILOS["Hilos de fondo\nreintento 5 min, respaldo 60 min,\nparte al central 10 min"]<br/>    DB[("SQLite WAL\nMINAT-datos/data/minat.db")]<br/>    FS[("storage/\nXML firmados y CDR")]<br/>  end<br/>  TAB["Tablets, mozo y cocina\n(navegador)"] -->|"Authorization: Equipo"| RED<br/>  RED --> API<br/>  V --> API<br/>  API -. sirve .-> POS<br/>  API --> DB<br/>  API --> FS<br/>  HILOS --> DB<br/>  API -->|"SOAP sincrono, espera 20 s\nsendBill, sendSummary, getStatus"| SUNAT[("SUNAT\nbillService")]<br/>  HILOS -->|"getStatusCdr"| CONS[("SUNAT\nbillConsultService")]<br/>  HILOS -->|"foto cifrada + espejo XML/CDR sin cifrar"| OD[("OneDrive\nMINAT-respaldo")]<br/>  HILOS -->|"parte sin comprobantes (opcional)"| CEN["MINAT Central"]<br/>  API -->|"RUC, DNI, tipo de cambio (opcional)"| EXT["APIs de terceros"]<br/>  GH["GitHub Releases"] -->|"actualizacion firmada"| PC<br/>```

### C.5 Arquitectura recomendada

Se conserva el motor tributario (`domain` y `sunat`), los candados de ambiente, el registro antes de enviar, la clasificación de códigos de SUNAT, la migración asistida, el respaldo cifrado y su ensayo. Los cambios son pocos y graduales:

```mermaid<br/>flowchart LR<br/>  subgraph Local["Local del cliente"]<br/>    CAJA["MINAT local\nFastAPI + SQLite WAL"]<br/>    BANDEJA[["Bandeja de envio persistente\n(la tabla de pendientes que ya existe)"]]<br/>    TRAB["Trabajador de envio\n(hilo aparte)"]<br/>    POS2["POS en su propio origen\ncon CSP"]<br/>    POS2 --> CAJA<br/>    CAJA -->|"responde a la caja en menos de 3 s"| BANDEJA --> TRAB<br/>  end<br/>  TRAB -->|"SOAP"| SUNAT2[("SUNAT")]<br/>  CAJA -->|"foto cifrada"| RESP[("Respaldo externo")]<br/>  CAJA -->|"parte"| CENTRAL<br/>  subgraph Nube["MINAT Central (despues del piloto)"]<br/>    CENTRAL["API central"] --> PG[("PostgreSQL")]<br/>    CENTRAL --> MON["Monitoreo y alertas"]<br/>    FIRMA["Llave de firma fuera de linea"]<br/>  end<br/>```

| Cambio | Cuándo |
|---|---|
| Sacar `.git` y los archivos de desarrollo del empaquetado; negar rutas con punto en `/local` | **Indispensable antes del piloto** |
| Una sola vía de informe de boletas y estado "informada por resumen" | **Indispensable antes del piloto** |
| Tasa de IGV con fecha de vigencia | **Indispensable antes del piloto** si el negocio califica |
| Responder a la caja apenas la boleta queda registrada y firmada, y terminar el envío en segundo plano | Antes de producción general |
| CSP, cabeceras y POS en otro origen | Antes de producción general |
| PostgreSQL en el central, cola dedicada, custodia de llaves en un servicio aparte y observabilidad | Solo si se va a SaaS (L.3) |

## D. Seguridad

Contra OWASP ASVS y Top 10. Pruebas no destructivas: lecturas HTTP al servidor local, lectura del ejecutable y revisión de código. No hubo prueba de intrusión manual.

| Tema | Estado | Evidencia | Hallazgo |
|---|---|---|---|
| Contraseñas | Bien | scrypt con sal propia | |
| Sesiones y tokens | Bien | Cookie `httpOnly`, `SameSite=Strict`, `Secure` fuera de desarrollo; 8 h de inactividad y 7 días de máximo | |
| Bloqueo de cuentas | Bien | 5 intentos y 15 min (`usuarios.py:81-82`) | |
| MFA | Débil | TOTP opcional, también para el maestro | AUD-07 |
| Recuperación de contraseñas | No existe | Sin ruta; la pantalla de entrada no la ofrece | AUD-16 |
| Permisos y autorización de rutas | Bien | `Permiso.ADMINISTRAR`; la tasa de IGV solo la cambia MINAT; pruebas de accesos | |
| Separación por RUC, IDOR y BOLA | Bien según las pruebas | La llave identifica al negocio; un negocio no cierra el ticket de otro (prueba); sin intrusión manual | |
| Emitir con el RUC de otro negocio | Bien | El emisor sale de la llave y lo pone el sistema, no la petición | |
| `.env` y credenciales SUNAT | Bien | `.env` fuera de git; Clave SOL y contraseña del certificado cifradas con la llave maestra | |
| Certificados PFX | Bien | 0 archivos `.pfx`, `.p12`, `.pem` o `.key` versionados; dentro de la base, cifrados | |
| Llaves de firma de MINAT | **Mal** | `secretos-licencias/clave-privada.pem` sin cifrar, bajo OneDrive | AUD-02 |
| Secretos en el `.exe` | Bien | Fuera de `.git`, el único archivo con forma de llave es el paquete público `certifi/cacert.pem` | |
| Secretos en Git del POS | **Mal** | Historial con Supabase, servido dentro del `.exe` | AUD-01 |
| Datos sensibles en logs | Bien | Ningún log imprime claves ni tokens | |
| Archivos expuestos | **Mal** | `/local/.git/*`, `/local/README.md`, `servir.py`, `emulador/` | AUD-01 |
| Respaldos | Bien, con una nota | Foto cifrada; carpeta solo para el dueño, MINAT y el sistema; espejo de XML y CDR sin cifrar a propósito | AUD-18 |
| Inyección SQL | Bien | SQLAlchemy parametrizado; los dos f-string usan nombres leídos de `sqlite_master` (`respaldo.py:464, 491`) | |
| XSS | Aceptable, sin segunda barrera | Consola en React; el POS escapa (168 usos frente a 61 puntos que escriben HTML); sin CSP | AUD-06 |
| CSRF | Bien | Consola con `SameSite=Strict`; la API de caja usa cabecera, no cookie | |
| SSRF | Bien | `actualizacion.py:86` rechaza destinos privados | |
| XXE | Bien | `resolve_entities=False`, `no_network=True` | |
| CORS | Bien | Sin credenciales; orígenes de red privada; GET, POST y PUT | |
| Validación de entrada | Bien | Pydantic con `extra="forbid"` | |
| Límite de peticiones | Parcial | Login por cuenta y enlace de equipos (10 fallos en 10 min por IP); nada general | AUD-17 |
| Dependencias | Bien | pip-audit 0 avisos | |
| Puerto local | Bien | Escucha en 127.0.0.1; la red del local entra solo por 8443 | |
| Actualizaciones automáticas | Bien, con la llave en riesgo | Firmadas y verificadas; vuelta atrás con `MINAT-anterior.exe` | AUD-02 |
| Integridad del instalador | Débil | `.exe` sin firma Authenticode (NotSigned); instalador sin construir | AUD-11 |
| Cabeceras de seguridad | No hay | Sin CSP, `frame-ancestors`, `nosniff`, `Referrer-Policy` ni HSTS | AUD-06 |

## E. SUNAT

### E.1 Revisión del motor (los 25 puntos pedidos)

| # | Tema | Resultado | Evidencia |
|---|---|---|---|
| 1 | Cálculo de IGV | Correcto en pruebas; tasa por negocio | Suite; `modelos.py:96` |
| 2 | Gravadas, exoneradas e inafectas | Soportadas, con exportación (9995) | `catalogos.py:116-121` |
| 3 | Redondeos | Cubiertos por pruebas | `test_money.py` |
| 4 | `Decimal` | En todo el dominio | `money.py` |
| 5 | XML UBL 2.1 | Generado y aceptado por BETA | D |
| 6 | Validación XSD | Solo factura y boleta | AUD-14 |
| 7 | Firma digital | XAdES-BES RSA-SHA256, verificada | E |
| 8 | Integridad del XML firmado | Se guardan los mismos bytes que se envían; `verificar_integridad` los compara | `emision.py:519-525`; E |
| 9 | Estructura del ZIP | Un XML por ZIP, nombre oficial | `empaquetado.py`; E |
| 10 | Numeración | Correlativos sin repetir ni saltar, puestos por el sistema | E (carga) |
| 11 | Facturas | Aceptadas en BETA; plazo de 3 días con alerta | D; `consultas.py:354-406` |
| 12 | Boletas | Aceptadas en BETA; **informadas dos veces** | D; E (AUD-03) |
| 13 | Notas de crédito | Aceptadas en BETA; evita anular dos veces | D; `consultas.py` `nota_que_anula` |
| 14 | Notas de débito | No existen | AUD-15 |
| 15 | Resumen diario | Aceptado en BETA, con ticket y consulta; correlativo propio | D; `resumenes.py` |
| 16 | Comunicación de baja | No existe; la NC tipo 01 cubre la anulación | AUD-15 |
| 17 | Lectura de CDR | Con comprobación estricta de RUC, serie, número y tipo | Suite |
| 18 | Consulta de tickets | Sí; si SUNAT rechaza el resumen, las boletas vuelven a la bandeja | `tributacion.py:339-400` |
| 19 | Observaciones | Probadas con constancias armadas, no con BETA | NV en BETA |
| 20 | Rechazos | Probados con constancias armadas; un rechazo real de BETA (2033) en agosto | E, D |
| 21 | Plazos | Factura 3 días y resumen 7, verificados contra la fuente. El envío individual de boletas tiene 5 días, y MINAT no lo usa como plazo propio | `consultas.py:35, 45`; Anexo 3 |
| 22 | Reintentos automáticos | Cada 5 min; los códigos de credenciales y de archivo ilegible esperan revisión | Suite |
| 23 | Conservación | XML y CDR en disco, espejo en el respaldo, verificación de integridad | E |
| 24 | Separación BETA y producción | Doble candado y ambiente anotado en la base | E |
| 25 | Contingencia | `docs/CONTINGENCIA.md` y `docs/PILOTO.md` escritos; sin simulacro | D; NV |

**Tasa de IGV del negocio (AUD-04).** Según la página de orientación de SUNAT, una MYPE con actividad principal de restaurante emite con 10.50% en 2026 (8% de IGV más 2.5% de IPM) y con 15% en 2027 (12% más 3%). Para calificar necesita que al menos el 70% de sus ingresos venga de esa actividad, ventas anuales de hasta 1700 UIT y no tener vinculación económica. Si no califica, emite con 18%.

MINAT guarda la tasa por negocio (`modelos.py:96`) y solo MINAT puede cambiarla, con auditoría (`maestro.py:306-350`). Pero la consola ofrece solo 18% y 10.5% (`index.html:4501-4503`), el texto de ayuda de la API dice "8 para una especial" (`maestro.py:301`) y el cambio rige "desde ahora", sin fecha de vigencia. Un piloto que empiece en noviembre cruza el 1/1/2027: si nadie cambia la tasa a medianoche, las boletas del 1 de enero salen con 10.5% en vez de 15%.

### E.2 Pruebas con SUNAT: qué es cada cosa

| Tipo | Qué hay | Fecha |
|---|---|---|
| Pruebas unitarias con mocks | La mayor parte de la suite: constancias armadas con el formato de SUNAT, clientes SOAP reemplazados | E, hoy |
| Integración local | Carga y E2E con SUNAT simulada (`SUNAT_ENV=simulado`, no sale a la red) | E, hoy |
| Pruebas anteriores documentadas | `docs/SUNAT_BETA_PRUEBAS.md`: 27/10 (01:07 y 01:09) y 28/10 08:37, con boleta, factura, nota de crédito y resumen aceptados (código 0). Usan el RUC ficticio 20123456789, un certificado autofirmado y las credenciales públicas de BETA. Las constancias están archivadas en `data/archivo/beta-20261028-083759`. Además, 20 constancias de BETA de agosto en `storage/`. El certificado de su firma no es un X.509 válido: en la muestra revisada lleva una marca de BETA y firma con RSA-SHA512, algo que el simulador no produce. Hay también un resumen rechazado con 2033 (correlativo repetido, corregido después) | D |
| Pruebas BETA de esta auditoría | Solo el WSDL de BETA: 200 en 0.458 s. **No se envió ningún documento**: no hubo autorización explícita | E |

Las 3 pruebas deseleccionadas de la suite son las que tocan BETA en vivo (marcador `beta`). Que BETA acepte un documento no certifica nada: BETA no valida el certificado ni los padrones como producción.

### E.3 ¿Qué pueden causar los fallos transitorios de SUNAT?

| Riesgo | ¿Puede pasar? | Por qué |
|---|---|---|
| Duplicación de comprobantes | No | El número lo pone el sistema; la caja reenvía con la misma `referencia_externa` y recibe el mismo comprobante; carga sin duplicados |
| Pérdida de correlativos | No | El registro se escribe como pendiente antes de llamar a SUNAT (`emision.py:512-536`) |
| Reemisión incorrecta | No | El reintento manda el mismo archivo firmado con el mismo número (prueba `test_se_reenvia_el_mismo_archivo_firmado_con_el_mismo_numero`) |
| Estados tributarios falsos | **Sí, en un caso** | Una boleta pendiente que viajó en un resumen aceptado sigue pendiente; si el reenvío individual vuelve con un rechazo, queda "rechazada" con el resumen anotado (reproducido, AUD-03) |
| Pérdida de XML o CDR | No en lo probado | Espejo en el respaldo; restauración fiel |
| Incumplimiento de plazos | Bajo, con alertas | Alertas de factura por vencer (3 días) y de boletas sin resumen (7 días). Una caída de internet de varios días igual vence el plazo |
| Aceptado localmente sin evidencia | No | Solo el CDR con código 0 que nombra el mismo documento marca aceptado; un HTTP 200 no basta |

### E.4 Normas verificadas en esta auditoría

| Norma | Qué dice | Cómo se verificó |
|---|---|---|
| RS 000003-2023/SUNAT, num. 12.1 c) de la RS 097-2012 | Factura y nota vinculada: "hasta en un plazo máximo de tres días calendario contado desde el día calendario siguiente" | PDF oficial leído |
| RS 114-2019/SUNAT, num. 7.3 de la RS 097-2012 | Se remite el resumen diario "salvo que opte por enviar, en lugar de ese resumen, un ejemplar de la boleta" | PDF oficial, texto extraído |
| RS 114-2019/SUNAT, art. 12 de la RS 097-2012 | Boleta enviada como ejemplar: "hasta en un plazo máximo de cinco días calendario"; "transcurrido ese plazo, solo puede enviar el resumen diario" | PDF oficial, texto extraído |
| RS 303-2018/SUNAT | Boleta electrónica: tipo y número de documento del adquirente cuando "el importe total por boleta de venta electrónica supere la suma de setecientos soles (S/ 700.00)" | PDF oficial, texto extraído |
| Orientación SUNAT, tasa reducida | 2026: 8% + 2.5% = 10.50%; 2027: 12% + 3% = 15%; requisitos MYPE | Página oficial leída |
| Orientación SUNAT, operatividad | Baja de factura: 7 días desde el CDR | Página oficial leída |
| Resumen diario: hasta el séptimo día | Plazo del resumen | Página de orientación vía buscador; texto del art. 21 no leído |
| Registro del certificado del emisor ante SUNAT | Si el SEE-Del Contribuyente exige comunicarlo | **NV**: `cpe.sunat.gob.pe` devolvió 403 |
| Texto consolidado vigente | Que ninguna norma posterior cambiara lo anterior | **NV** |

## F. Base de datos, respaldo y continuidad

### F.1 Preguntas obligatorias

| Pregunta | Respuesta | Evidencia |
|---|---|---|
| ¿Claves foráneas y únicas? | Sí: `foreign_keys=ON` en cada conexión; restricciones únicas en correlativos y resúmenes | `database.py:47`; `resumenes.py` |
| ¿WAL? | Sí | `database.py:48` |
| ¿Transacciones atómicas? | Sí en emisión (registro y commit antes de enviar) y en el salón (`UPDATE ... WHERE rev = :rev_base`) | C, E |
| ¿Dos comprobantes con el mismo correlativo? | No ocurrió con 20 cajas a la vez ni en 60 s sostenidos | E |
| ¿Dos cajeros a la vez? | Sin errores ni duplicados; latencia p95 de 740 ms con 10 a la vez | E |
| ¿Corte de energía durante una emisión? | Si ya hubo commit, el pendiente sobrevive y se reintenta; si no, no se gastó número | C (`emision.py:512-536`), suite |
| ¿Disco lleno? | No se probó | NV |
| ¿Base corrupta? | Se restaura la última foto cifrada (como máximo 60 min atrás) y los XML del espejo; el ensayo adelanta la serie para no reusar números (B001 de 21 a 27) | E (ensayo); la corrupción no se simuló |
| ¿Respaldos automáticos consistentes? | Sí: foto cifrada horaria más espejo; la última, de las 18:05 | E |
| ¿Restauración probada? | Sí, en esta PC: copia fiel | E; en otra PC, NV |
| ¿Se recuperan XML, CDR y ventas? | Sí: 22 XML, 23 constancias, 2 certificados byte a byte; 22 comprobantes y 3 negocios | E |
| ¿Migraciones reversibles? | 13 con `downgrade`, y copia de la base antes de actualizar | C |
| ¿PostgreSQL en el central? | El central usa SQLAlchemy y no depende de SQLite. Haría falta: URL de psycopg, migraciones propias del central, aislamiento por cliente, copias con recuperación a un punto en el tiempo, y probar el central con PostgreSQL en la CI | NV |

Hallazgo de la instalación de desarrollo, sin efecto en el piloto: `verificar_integridad` marca 2 XML reemplazados (B001-1 y B001-2) y el respaldo trae 4 XML sin registro (B001-24 a 27). Son pruebas BETA del 27/10 apartadas el 28/10 (AUD-21). La herramienta los detectó, que es lo que tenía que hacer.

### F.2 Los 13 escenarios de continuidad

| # | Escenario | Qué hace MINAT hoy | Qué debería hacer | Prueba automática | Riesgo | Impacto tributario | Recuperación | Corrección | Puntos |
|---|---|---|---|---|---|---|---|---|---:|
| 1 | Se corta internet durante una venta | Registra la boleta, la caja recibe 502 y el POS lo explica (`minat.js:290-297`); reintento cada 5 min | Lo mismo, sin hacer esperar a la caja | Sí (`test_reintento_pendientes.py`) | Bajo | Ninguno si llega en plazo | Sola, hasta 5 min después de volver la red (por configuración; no se cronometró) | AUD-09 | 1 |
| 2 | SUNAT no responde | Espera hasta 20 s; los códigos 0100 a 0999 quedan pendientes y se reintentan | No retener la venta | Sí | Medio (caja lenta) | Ninguno en plazo | Sola | AUD-09 | 1 |
| 3 | Windows se reinicia | Lo confirmado sobrevive (WAL); lo pendiente se reintenta al volver | Arrancar solo con Windows | Pendiente que sobrevive a matar el proceso (suite); arranque automático: NV | Medio | Ninguno | Sin datos | Instalador con inicio automático (AUD-11) | 0.5 |
| 4 | Se apaga la computadora | Igual que el 3; las tablets quedan sin servidor | Las tablets siguen tomando pedidos y los mandan después | Encolado del POS (C); con la PC apagada: NV | Alto (punto único) | Ninguno si se vuelve en plazo | Sin datos | Simulacro y UPS | 0.5 |
| 5 | Se corrompe SQLite | Restaurar la foto y el espejo | Detectarlo y avisar | Ensayo de restauración (E); corrupción: NV | Alto | Hasta 60 min de registros por rehacer desde los XML | Sin datos | Ensayo en otra PC (AUD-10) | 0.5 |
| 6 | Se extravía el certificado | Está cifrado en la base y en el respaldo | Igual | Ensayo: "certificado abre" (E) | Bajo | Ninguno | Con la llave maestra | Guardar la llave maestra fuera de la PC | 1 |
| 7 | Vence el certificado | Alerta 30 días antes (`consultas.py:37`) | Además, bloquear la emisión con un mensaje claro | Alerta (suite); el día del vencimiento: NV | Medio | Rechazos si se emite vencido | Renovar con la entidad emisora | Prueba del día del vencimiento | 0.5 |
| 8 | Vence la licencia de MINAT | Aviso 7 días antes, 5 de gracia, luego no emite; lo emitido se consulta y se exporta | Igual | Sí (`test_licencia.py`) | Medio | Ninguno: no se borra nada | Licencia nueva | | 1 |
| 9 | Una actualización falla | Firma verificada; copia de la base antes de migrar; migración que falla cerrada; `MINAT-anterior.exe` | Igual | Por partes (suite); actualización real de punta a punta: NV | Medio | Ninguno si no arranca | Renombrar el anterior y reponer la base | Ensayo de actualización en la PC del piloto | 0.5 |
| 10 | Se pierde la computadora principal | `MINAT.exe --restaurar` con la llave maestra | Igual, practicado | En esta PC (E y D); en otra: NV | Alto | Plazos corren mientras tanto | Sin datos | AUD-10 | 0.5 |
| 11 | Una caja o tablet se desconecta | Pasa a modo local; el guardado concurrente no pierde cambios; un equipo dado de baja queda afuera | Igual | E2E de hoy (E) | Bajo | Ninguno | Al reconectar | | 1 |
| 12 | Dos usuarios emiten a la vez | Correlativos correctos | Igual | Carga (E) | Bajo | Ninguno | | | 1 |
| 13 | Falla mientras el envío está en curso | Pendiente; el reintento espera un margen y, ante 1033, pide la constancia con `getStatusCdr` | Igual | Sí (suite); `getStatusCdr` de producción: NV | Medio | Estado falso posible con el resumen (AUD-03) | Sola | AUD-03, AUD-05 | 0.5 |

## G. Rendimiento

Todo en local y aislado. Equipo: Windows 11 Home, Python 3.13.0, 16 procesadores lógicos. Nada de esto es capacidad garantizada en producción.

### G.1 Por etapa, sin red ni base (200 repeticiones cada una)

| Etapa | Boleta de 1 línea: p50 / p95 / p99 | Boleta de 10 líneas: p50 / p95 / p99 |
|---|---|---|
| Calcular totales e IGV | 0.02 / 0.04 / 0.10 ms | 0.09 / 0.18 / 0.35 ms |
| Generar XML UBL 2.1 | 0.23 / 0.63 / 1.24 ms | 0.75 / 1.25 / 1.47 ms |
| Firmar (XAdES-BES) | 0.89 / 1.44 / 2.11 ms | 1.70 / 3.02 / 5.38 ms |
| Verificar la firma | 0.35 / 0.59 / 0.81 ms | 1.16 / 2.16 / 2.63 ms |
| Armar el ZIP | 0.11 / 0.19 / 0.23 ms | 0.18 / 0.31 / 0.42 ms |
| Tamaño | XML firmado 8483 B, ZIP 3045 B | XML firmado 25 952 B, ZIP 3276 B |

### G.2 Emisión de punta a punta por HTTP (SUNAT simulada)

| A la vez | Peticiones | p50 | p95 | p99 | Máximo | Errores | Por segundo |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 3 | 51 ms | 55 ms | 56 ms | 56 ms | 0 | 4.0 |
| 3 | 9 | 164 ms | 197 ms | 202 ms | 203 ms | 0 | 5.7 |
| 5 | 15 | 159 ms | 287 ms | 315 ms | 323 ms | 0 | 7.2 |
| 10 | 30 | 437 ms | 740 ms | 772 ms | 782 ms | 0 | 7.3 |
| 20 | 60 | 627 ms | 1330 ms | 1450 ms | 1516 ms | 0 | 7.7 |

5 cajas emitiendo sin pausa durante 60 s: 1289 boletas, 0 errores, 21.5 por segundo, p50 140 ms, p95 728 ms, p99 1414 ms, máximo 3537 ms. Memoria del servidor entre 99 y 111 MB, sin crecer con el uso; 68.1 s de CPU acumulados. En la base, 1407 comprobantes para 1407 boletas pedidas, sin repetidos ni saltos.

Las etapas puras pesan de 1.4 a 3 ms de los ~51 ms de una emisión; el resto es HTTP, base, escritura de archivos y la SUNAT simulada (no se perfiló más fino). Con SUNAT BETA de verdad, cada llamada tardó de 181 a 396 ms el 28/10, y la consulta del resumen 3.2 s con la espera incluida (D).

**No se midió:** tiempo de una venta completa con la cajera, tiempo de respuesta del POS en el navegador, la impresora, la red wifi del local, varios días de uso seguido, recuperación cronometrada tras una caída ni PostgreSQL.

### G.3 ¿El SOAP bloquea la venta? ¿Hace falta una cola?

Sí, bloquea. La emisión llama a SUNAT dentro de la misma petición (`emision.py:540`) y espera hasta 20 s (`config.py:49`), con 200 hilos disponibles (`config.py:41`). Con SUNAT lenta, cada venta tarda lo que tarda SUNAT; con SUNAT caída, cada venta espera el tiempo completo antes de quedar pendiente.

La cola persistente ya existe: es la tabla de pendientes más el reintento. Lo que falta es usarla en el camino normal:

1. Registrar y firmar.
2. Responder a la caja con una espera corta, de 2 a 3 s.
3. Dejar que el trabajador termine el envío.

Para un local con 1 a 3 cajas no es un bloqueador del piloto; para producción general sí conviene (AUD-09).

## H. Experiencia de usuario

### H.1 Qué se vio de verdad

| Qué | Cómo | Nivel |
|---|---|---|
| Entrada a la consola | Captura real a 1366 x 800 (Edge sin ventana, 18:32) | E |
| POS: inicio, caja y cocina | Capturas reales a 1280 x 800. Sin un equipo enlazado, las tres abren el selector "¿En qué local?" con el código de la sede | E |
| POS del mozo en celular | Captura real a 412 x 915 | E |
| Sincronización entre equipos | E2E con dos navegadores | E |
| Pantallas de la consola con datos | Capturas con API simulada, hechas hoy durante el desarrollo (no en esta auditoría) | D |
| Venta completa, productos, clientes, impresión | No se recorrieron | NV |

### H.2 Por pantalla

| Pantalla | Observación | Nivel |
|---|---|---|
| Inicio de sesión | Clara, con la marca de MINAT. No ofrece recuperar la contraseña; la página no tiene título (la pestaña muestra la dirección) | E |
| Panel "Hoy" y alertas | Lenguaje llano ("Todavía sin constancia de SUNAT", "requieren acción"); botón de reintento en las alertas que lo necesitan | C, D |
| Punto de venta | Selector de sede claro, con botones grandes y aptos para el tacto; la versión de celular se apila bien. Las sedes libres tienen muy poco contraste, a propósito, y no se midió | E |
| Comprobantes | Consulta, detalle con datos reales, descarga por comprobante | C |
| Productos y clientes | En `admin.html` del POS; no se recorrieron | NV |
| Reportes | Panel de contabilidad (las NC restan, lo rechazado no es venta) | C |
| Configuración, certificados y licencias | Ficha del negocio con certificado, tasa, licencia y equipos del salón | C, D |
| Panel de administración | La consola completa es el panel del operador de MINAT | C |
| Errores | Mensajes que dicen qué hacer ("Demasiados códigos equivocados. Espera unos minutos y pide uno nuevo.", "La tasa de IGV la ajusta MINAT, no el negocio.") | C |
| Impresión de tickets | No probada con la impresora del negocio | NV |

### H.3 ¿Sirve para una cajera sin conocimientos técnicos?

**Probablemente sí, pero no está verificado.** La cajera solo usa el POS del negocio: un sistema hecho para ese local, con pantallas grandes y un caso 502 explicado en palabras simples. Todo lo administrativo (certificado, Clave SOL, tasa y licencias) queda en la consola, en manos de MINAT. Hasta que la cajera haga el simulacro de `docs/PILOTO.md` (sección 4) con el ticket impreso de verdad, esto es una suposición razonable y no un hecho.

## I. Comercialización

### I.1 Licencias, instalación, actualizaciones y soporte

| Tema | Estado | Nivel |
|---|---|---|
| Instalación en Windows | `.exe` de una pieza probado en esta PC; instalador Inno sin construir; sin firma Authenticode (SmartScreen lo tratará como desconocido) | D, E |
| Activación | Código firmado que crea al maestro | E (suite) |
| Licencias firmadas, vencimientos y renovación | Aviso 7 días antes y 5 de gracia; renovar es pegar un código nuevo | E (suite) |
| Control de suscripciones | Manual: el operador emite cada licencia | C |
| Acceso a históricos con la licencia vencida | Se consultan y exportan; no se borra nada | E (suite) |
| Protección del ejecutable | Nada que proteger fuera de `.git`: no lleva secretos de MINAT | E |
| Actualizaciones automáticas | Firmadas, verificadas, con vuelta atrás; falta un ensayo real de punta a punta | E, NV |
| Exportación de datos | Descarga por comprobante y espejo completo en la carpeta del respaldo; no hay exportación masiva desde la consola | C |
| Desinstalación | Sin instalador no hay desinstalador | NV |
| Recuperación de licencias | Se emite otra | C |
| Equipos nuevos | `--restaurar` probado en esta PC; en otra: NV | D, NV |
| Soporte | Tabla de `docs/PILOTO.md` (sección 8) en "(completar)" | C |

### I.2 ¿Puede el cliente operar sin el desarrollador?

**Para el día a día, sí; para todo lo demás, no.** Vender, emitir, cerrar caja y ver alertas lo hace el local solo. Activar, dar de alta el negocio, cargar el certificado y la Clave SOL, emitir y renovar licencias, cambiar la tasa de IGV, restaurar y actualizar requieren al operador de MINAT. Para un piloto supervisado eso es correcto. Para 100 clientes es el cuello de botella (L.3).

### I.3 Software, producto, SaaS y PSE

- **Software técnicamente operativo:** sí, en laboratorio y en BETA.
- **Producto comercial mantenible:** todavía no. Faltan CI corriendo, instalador firmado, soporte definido y recuperación de cuentas.
- **Servicio SaaS escalable:** no (C.5, L.3).
- **PSE:** según la información de SUNAT recogida vía buscador, el Proveedor de Servicios Electrónicos presta servicios "en nombre del emisor" y firma con su propio certificado; su registro lo creó la RS 199-2015/SUNAT, con cambios de la RS 108-2022/SUNAT. Si se le exige ISO/IEC 27001 hoy es NV.

  En el modelo del piloto, el negocio emite desde su propia PC, con su certificado y su usuario SOL secundario (SEE-Del Contribuyente), y MINAT vende el software y el soporte. Eso no equivale a ser PSE, pero tampoco lo descarta, porque el operador de MINAT custodia la llave maestra y las credenciales del cliente. **Vender software no acredita a nadie como PSE.** La respuesta escrita de un contador o abogado tributario que pide `docs/PILOTO.md` sigue pendiente, y es requisito antes del piloto (AUD-12).

### I.4 Adaptabilidad por rubro

| Pregunta | Respuesta | Evidencia |
|---|---|---|
| ¿Hay configuración por rubro? | Sí, como dato: `Negocio.segmento` y `Negocio.interfaz` | `modelos.py:45, 77`; `interfaces.py` |
| ¿Se pueden activar módulos? | No: una interfaz es un paquete entero | `interfaces.py` |
| ¿Hay permisos por módulo? | No; los permisos son por acción | `accesos.py` |
| ¿El backend soporta procesos de cada rubro? | Solo el de restaurante. Faltan inventario, códigos de barra y unidades variadas (ferretería y tienda), y detracciones (servicios) | grep sin `detracci` en `app/` |
| ¿Un solo motor tributario? | Sí | `app/tributacion` |
| ¿La interfaz afecta las reglas de negocio? | No: es estática y llama a la API | `main.py:157-176` |
| ¿Se agregan módulos sin duplicar el sistema? | Casi: el catálogo admite más entradas, pero `/local` monta una sola carpeta | `interfaces.py:45-80`; `main.py:176` |

**Hoy la adaptabilidad es real a nivel de datos y conceptual a nivel de producto:** existe una sola interfaz, `restaurante`. La implementación más simple para vender a otros rubros, sin construir cuatro aplicaciones:

1. Un núcleo de POS común: catálogo, venta, cobro y comprobante.
2. Por rubro, una plantilla de configuración con las pantallas activas, los campos y los atajos.
3. Módulos opcionales (inventario, mesas y cocina, detracciones) activados por la licencia, que ya es un documento firmado y puede llevar la lista de módulos.
4. Un único motor tributario.
5. Montar cada interfaz del catálogo en su propia ruta.

## J. Bloqueadores críticos

Lo que impide instalar MINAT para emitir comprobantes reales en el negocio. Cada uno se da por cerrado con la prueba de la tabla del Anexo 1.

| # | Bloqueador | Hallazgo | Regla que lo hace bloquear |
|---|---|---|---|
| J1 | `.git` del POS dentro del `.exe` y servido en `/local`; llave de Supabase en ese historial | AUD-01 | Vulnerabilidad alta trivial de corregir; no se sale con ella al local |
| J2 | Doble informe de boletas y estado falso "rechazada" | AUD-03 | Riesgo de duplicación (producción) y flujo tributario sin validar (piloto) |
| J3 | Tasa de IGV del negocio sin determinar y sin cambio programado para el 1/1/2027 | AUD-04 | Flujo tributario sin validar |
| J4 | Sin corrida BETA con el emisor real, ni rechazo y observación de BETA | AUD-05 | Flujo tributario sin validar |
| J5 | Boletas de más de S/ 700 sin el documento del cliente | AUD-08 | Flujo tributario sin validar (requisito de la RS 303-2018) |
| J6 | Llave de firma sin cifrar en OneDrive | AUD-02 | Raíz de confianza de licencias y actualizaciones expuesta |
| J7 | Respuesta sobre PSE, términos firmados, soporte con nombres, simulacro con la cajera y restauración en otra PC | AUD-10, AUD-12 | Contingencia sin practicar y responsabilidades sin definir |

Si el negocio entrega bolsas plásticas cobradas, AUD-13 (ICBPER) se suma a esta lista.

## K. Plan de corrección

Esfuerzos aproximados, de una persona que conoce el código; no incluyen esperas de terceros.

| Prioridad | Acción | Hallazgos | Depende de | Impacto | Esfuerzo |
|---|---|---|---|---|---|
| P0 | Empaquetar el POS con una lista blanca (sin `.git`, `emulador/`, `servir.py`, `arrancar.bat` ni `README.md`), negar en `/local` las rutas que empiezan con punto, reconstruir el `.exe` y agregar una prueba sobre su contenido | AUD-01 | | Alto | 2 a 4 h |
| P0 | Rotar la llave de Supabase y pausar o borrar ese proyecto | AUD-01 | Acceso a Supabase | Alto | 30 min |
| P0 | Ciclo boleta-resumen: una sola vía (la individual, que MINAT ya usa); el resumen solo para lo que no se pudo enviar en 5 días y para anulaciones; estado "informada por resumen" que apague el reintento; alinear `revisar_produccion` y alertas; convertir la reproducción de esta auditoría en prueba de regresión | AUD-03 | Conformidad del contador | Alto | 1 día |
| P0 | Tasa de IGV con fecha de vigencia, opción de 15% para 2027, texto de ayuda corregido y alerta 7 días antes del cambio | AUD-04 | Decisión del contador sobre el régimen del negocio | Alto | 1 día |
| P0 | Exigir DNI o RUC en boletas de más de S/ 700, con mensaje claro en la caja | AUD-08 | | Medio | 2 a 3 h |
| P0 | Cifrar la llave de firma con frase y sacarla de OneDrive, con copia fuera de línea | AUD-02 | | Alto | 1 h |
| P0 | TOTP obligatorio para el maestro y los administradores | AUD-07 | | Medio | 3 a 4 h |
| P0, si aplica | ICBPER (tributo 7152) | AUD-13 | Saber si el negocio cobra bolsas | Medio | 1 día más BETA |
| P1 | Corrida BETA con el emisor real en una instalación aparte, con autorización: boleta, factura, NC y resumen; provocar un rechazo y una observación | AUD-05 | Todos los P0 y los datos del negocio | Alto | Medio día |
| P1 | Simulacro con la cajera, ticket impreso en la impresora real | AUD-19 | Corrida BETA | Alto | Medio día |
| P1 | Restaurar en otra PC, cronometrado | AUD-10 | Llave maestra guardada fuera | Alto | Medio día |
| P1 | Respuesta escrita sobre PSE, términos del piloto y tabla de soporte | AUD-12 | Contador o abogado | Alto | Externo |
| P2 | Cabeceras de seguridad, CSP y POS en otro origen | AUD-06 | | Medio | 1 a 2 días |
| P2 | Envío en segundo plano con espera corta para la caja | AUD-09 | | Medio | 2 a 3 días |
| P2 | CI corriendo, instalador construido y probado, firma de código del `.exe` y del instalador | AUD-11 | Decidir la visibilidad del repo; comprar el certificado de firma de código | Medio | 2 a 3 días |
| P2 | XSD locales de nota de crédito y resumen | AUD-14 | | Bajo | Medio día |
| P2 | Recuperación de cuenta con código firmado, límite general de peticiones, título de la consola | AUD-16, AUD-17, AUD-19 | | Bajo | 1 día |
| P3 | Nota de débito y comunicación de baja | AUD-15 | | Bajo para el negocio | 2 a 3 días más BETA |
| P3 | Interfaces por rubro, módulos por licencia y detracciones | AUD-20 | Decisión comercial | Alto para vender | Semanas |
| P3 | Central con PostgreSQL, cola dedicada, custodia de llaves y observabilidad | | Decisión SaaS | Alto para escalar | Meses |

## L. Roadmap

### L.1 Para el piloto del negocio

1. Todos los P0 de la sección K, con sus pruebas.
2. Lo que pone el negocio: alta como emisor electrónico, certificado, usuario SOL secundario y definición de su régimen de IGV con el contador.
3. Los P1: corrida BETA con el emisor real, simulacro con la cajera, restauración en otra PC, respuesta sobre PSE, términos firmados y soporte con nombres.
4. Instalación limpia en producción con `SUNAT_ALLOW_PRODUCTION=false`, autorización expresa del dueño de MINAT, **una sola boleta real** buscada en la consulta de SUNAT y el primer cierre del día revisado (sección 5 de `docs/PILOTO.md`).
5. Revisión diaria de alertas durante el piloto y revisión semanal de `REVISION.txt` y del respaldo.
6. Si el piloto cruza el 1/1/2027, comprobar ese día que la tasa cambió sola.

### L.2 Para producción comercial general

- 30 a 60 días de piloto sin incidentes críticos, con su registro.
- Todos los P2.
- Central activo con alertas de instalaciones que dejaron de emitir, certificados por vencer y pendientes.
- Procedimiento de actualización escalonada, primero en un local.
- Contrato tipo, con la custodia de credenciales y datos personales (Ley 29733) revisados por un abogado.
- Soporte con horario y tiempos de respuesta.
- Revisión de seguridad independiente.

### L.3 Para escalar a 100 empresas

Primero hay que decidir el modelo.

- **Si sigue instalado en cada local:**
  - interfaces por rubro sobre un núcleo común;
  - licencias con módulos;
  - actualizaciones escalonadas;
  - telemetría por el central;
  - soporte remoto;
  - autoservicio para renovar licencias y certificados (hoy todo pasa por el operador).
- **Si pasa a SaaS:**
  - la pregunta de PSE se vuelve central, y con ella ISO/IEC 27001 si corresponde;
  - PostgreSQL;
  - una cola de emisión dedicada;
  - certificados de clientes en un servicio de custodia de llaves;
  - aislamiento por cliente probado;
  - monitoreo y guardias;
  - recuperación ante desastres con objetivos medidos.

En los dos casos, el motor tributario actual se conserva.

## M. Dictamen final

### **APTO SOLO PARA PILOTO SIMULADO**

MINAT funciona en laboratorio y con SUNAT BETA, y su motor tributario, su numeración y su recuperación están respaldados por evidencia ejecutada. No puede instalarse todavía para emitir comprobantes reales en un negocio, por tres razones:

- expone el historial del POS dentro de su ejecutable;
- informa las boletas por dos vías y puede dejar estados falsos;
- no se validó con el emisor real ni con su régimen de IGV.

Pasa a **APTO PARA PILOTO REAL CONTROLADO** cuando J1 a J7 estén cerrados con las pruebas del Anexo 1. No hace falta otra auditoría completa para eso: basta con verificar esas pruebas.

### Resumen en el formato pedido

**MINAT - AUDITORÍA PRECOMERCIAL**

- **Versión realmente evaluada:** 0.9.0, código y ejecutable `dist/piloto-0.9.0/MINAT.exe`.
- **Fecha:** 28/10/2026.
- **Commit evaluado:** `94add65` (rama `minat-1.0`, sin subir).
- **Arquitectura identificada:** monolito modular FastAPI con SQLite (WAL), instalado en la PC de caja (PyInstaller y pywebview). El POS es estático y lo sirve el mismo proceso en `/local`; las tablets entran por HTTPS 8443; el SOAP con SUNAT es síncrono; el respaldo va cifrado a OneDrive; el central es opcional.
- **Pruebas ejecutadas:** la suite (1053 aprobadas, 1 omitida, 3 de BETA en vivo deseleccionadas), 2 pruebas aisladas de esta auditoría, E2E de dos navegadores, carga de 1 a 20 cajas y 60 s sostenidos, medición por etapa, ensayo de restauración, verificación de integridad y revisión de la instalación.
- **Pruebas aprobadas:** 1053 de la suite, las 2 aisladas (que confirman un defecto), el E2E, la carga (0 errores) y el ensayo (fiel).
- **Pruebas fallidas:** 0.
- **Cobertura:** 93% de `app/`.
- **Vulnerabilidades críticas:** 0 confirmadas.
- **Vulnerabilidades altas:** 2 de seguridad (AUD-01 y AUD-02).
- **Riesgos tributarios:** doble informe de boletas y estado falso (AUD-03); tasa del régimen y su cambio del 1/1/2027 (AUD-04); emisor real sin validar (AUD-05); documento sobre S/ 700 (AUD-08); ICBPER si aplica (AUD-13); sin ND ni baja (AUD-15); `getStatusCdr` de producción NV.
- **Bloqueadores del piloto:** 7 (J1 a J7).
- **Índice de preparación:** 71/100 (70.8). Techo sin escribir código: 82.
- **Confianza en la evaluación:** media. Alta en integridad, arquitectura y pruebas; media en SUNAT y continuidad; baja en experiencia de usuario. Hay conflicto de interés del auditor.
- **¿Apto para pruebas con SUNAT BETA?** **Sí.** Ya funcionó el 28/10 con el código actual de XML, y producción está bloqueada por defecto. Lo siguiente es BETA con el emisor real, en instalación aparte.
- **¿Apto para piloto supervisado en negocio real?** **No todavía.** Faltan J1 a J7, casi todos de horas o un día de trabajo, más la respuesta del contador.
- **¿Apto para producción comercial general?** **No.** Además del piloto, faltan los P2 (CI, instalador firmado, cabeceras, envío en segundo plano, recuperación de cuentas) y un piloto sin incidentes.
- **¿Apto para operación SaaS multiempresa?** **No.** La arquitectura es de un nodo por local, PostgreSQL no está probado y el marco PSE no está resuelto.
- **Próximas cinco acciones prioritarias:**
  1. Quitar `.git` y los archivos de desarrollo del `.exe`, negar rutas con punto en `/local` y rotar Supabase.
  2. Corregir el ciclo boleta-resumen (una vía, estado "informada por resumen") con la conformidad del contador.
  3. Definir con el contador la tasa del negocio e implementar la tasa con vigencia y la regla de S/ 700.
  4. Cifrar y sacar de OneDrive la llave de firma, y exigir TOTP al maestro.
  5. Hacer en una instalación aparte la corrida BETA con el emisor real, el simulacro con la cajera y la restauración en otra PC, y completar PSE, términos y soporte.

### Respuesta a la pregunta final

**¿Qué tan preparado está MINAT hoy?** Un 71/100 con la rúbrica de esta auditoría. Es muy sólido en lo que más cuesta construir: cálculo, XML, firma, numeración bajo concurrencia, separación de ambientes, respaldo y restauración, todo con evidencia ejecutada. Está flojo en lo que está entre el código y el negocio real: validación con el emisor real, régimen de IGV del cliente, empaquetado, custodia de llaves y procedimientos practicados.

**¿Qué impide probarlo con un negocio real?** Los siete bloqueadores de la sección J. Dos son de fondo tributario: la vía de informe de boletas y la tasa del negocio. Dos son de seguridad y se corrigen en horas: el `.git` dentro del `.exe` y la llave de firma. Los demás son de validación y de acuerdos: emisor real en BETA, la regla de S/ 700, PSE, términos, soporte, simulacro y restauración en otra PC.

**¿Qué hay que corregir exactamente antes del primer negocio?** Los P0 de la sección K, en ese orden y con sus pruebas, y después los P1. Ninguno exige reescribir MINAT.

## Anexo 1. Tabla de hallazgos

| ID | Severidad | Componente | Archivo y línea | Descripción | Evidencia | Consecuencia | Recomendación | Prueba para darlo por resuelto |
|---|---|---|---|---|---|---|---|---|
| AUD-01 | ALTA | Empaquetado y POS servido | `despliegue/construir_escritorio.py:97`; `despliegue/escritorio_app.py:170`; `app/main.py:176` | El `.exe` lleva la carpeta del POS completa (con `.git`, `emulador/`, `servir.py`, `arrancar.bat`, `README.md`) y MINAT la sirve sin autenticación en `/local` | Contenido del `.exe`: 415 de 457 entradas de `interfaz/` son `.git`. `GET /local/.git/HEAD` y `/local/.git/config` dan 200. Objetos sueltos (0 packs), 25 commits, 37 líneas del historial mencionan Supabase. La config no lleva credenciales en la URL | Cualquiera en la red del local descarga el historial del POS con la llave de Supabase y el código | Lista blanca al empaquetar; negar rutas con punto en `/local`; rotar la llave y pausar o borrar el proyecto de Supabase | Contenido del `.exe` nuevo sin esas entradas; `GET /local/.git/HEAD` da 404 en el `.exe` instalado; prueba automática sobre el contenido; rotación confirmada |
| AUD-02 | ALTA | Licencias y actualizaciones | `app/core/firma.py:35`; `app/core/config.py:273-280` | La llave privada que firma licencias, activaciones y actualizaciones está sin cifrar dentro de la carpeta del proyecto, sincronizada con OneDrive | Archivo presente, sin cabecera `ENCRYPTED`, ignorado por git; el proyecto vive bajo OneDrive. El propio `config.py` advierte este riesgo | Quien entre a la cuenta de OneDrive emite licencias y activaciones válidas y, con cualquier canal de distribución, firma una actualización que las instalaciones aceptan | Cifrar con frase (`openssl pkcs8 -topk8 -v2 aes-256-cbc`), mover fuera de OneDrive a un medio fuera de línea con copia, registrar quién la custodia | El archivo ya no está bajo OneDrive; abre solo con frase; `generar_licencia` funciona pidiendo la frase |
| AUD-03 | ALTA (tributario) | Boletas y resumen diario | `app/tributacion/emision.py:540`; `app/negocios/consultas.py:170-190`; `app/negocios/comprobantes.py:447-458`; `app/tributacion/reintento.py:300-305`; `app/api/routes/tributacion.py:214-270` | Cada boleta se envía sola y además entra al resumen del día; la norma plantea una vía u otra. Una boleta pendiente que viaja en un resumen aceptado sigue pendiente y se reenvía sola | Prueba aislada (E): una boleta aceptada entra igual al resumen (`informadas: 1`); una pendiente informada por resumen queda `rechazado` con `resumen_diario = RC-20261028-1` tras un rechazo simulado del reenvío. BETA acepta el doble informe (D). Ya figuraba como pendiente en `RELEASE_CHECKLIST.md:42` y `AUDITORIA_MINAT.md:53` | Doble informe de la misma venta ante SUNAT; o, si producción rechaza, boletas que vuelven a la bandeja cada cierre y alertas críticas falsas a los 7 días. Una boleta válida e informada puede quedar "rechazada" y salir de los totales | Una sola vía (individual); el resumen solo para lo no enviado en 5 días y para anulaciones; estado "informada por resumen" que apague el reintento; alinear alertas y `revisar_produccion` | Pruebas: una boleta aceptada no entra al resumen; una informada por resumen no se reenvía; corrida BETA con los cuatro casos; primer cierre en producción revisado |
| AUD-04 | ALTA si el negocio califica (tributario) | Tasa de IGV | `app/negocios/modelos.py:96`; `app/api/routes/maestro.py:298-302, 306-350`; `app/web/consola/index.html:4501-4503` | Tasa por negocio, cambio manual que rige "desde ahora"; la consola ofrece 18% y 10.5%; sin 15% ni vigencia por fecha; la ayuda dice "8 para una especial" | Orientación SUNAT: 10.50% en 2026 y 15% en 2027 para restaurantes MYPE que califican; el piloto cruza el 1/1/2027 | Boletas del 1 de enero a 10.5% (IGV de menos) si nadie cambia la tasa a medianoche, o a 18% si el negocio califica y no se configuró | Definir el régimen con el contador; tasa con desde y hasta; opción de 15%; alerta previa; corregir la ayuda | Prueba: una venta a las 23:59 del 31/12 y otra a las 00:01 del 1/1 salen con la tasa correcta sin intervención; constancia del contador |
| AUD-05 | ALTA (bloqueo por validación) | Emisor real | `docs/PILOTO.md` sección 3; `tests/test_beta_real.py` | Sin corrida BETA con el RUC, la razón social, el certificado y el usuario SOL del negocio; sin rechazo ni observación de BETA; `getStatusCdr` de producción sin probar | `SUNAT_BETA_PRUEBAS.md` usa RUC ficticio y certificado autofirmado; esta auditoría no envió nada | El primer comprobante real puede fallar por datos del emisor, certificado o credenciales; la recuperación de constancias en producción no está probada | Hacer la sección 3 de `PILOTO.md` con autorización; documentar códigos y tiempos | `SUNAT_BETA_PRUEBAS.md` con la corrida del emisor real; alertas de rechazo y observación vistas en la consola |
| AUD-06 | MEDIA | Endurecimiento web | `app/main.py:102-152`; `app/web/consola/index.html:2361` | Sin cabeceras de seguridad. La consola y el POS comparten origen y el POS guarda la llave de emisión del negocio en `localStorage` | Ninguna coincidencia de CSP, `X-Frame-Options`, HSTS, etc. en `app/`; `abrirInterfaz` escribe `chifa.minat` con la llave; el POS tiene 61 puntos que escriben HTML (escapa en 168 usos) | Un XSS en el POS podría usar la sesión abierta de la consola en ese navegador y leer la llave de emisión; la consola podría embeberse en otro sitio | Middleware con CSP, `frame-ancestors 'none'`, `nosniff`, `Referrer-Policy` y HSTS en 8443; POS en otro puerto u origen | Prueba que verifica las cabeceras en `/consola/` y `/local/` |
| AUD-07 | MEDIA | Autenticación | `app/core/usuarios.py:190, 498` | El TOTP existe pero es opcional, incluso para el maestro que maneja certificados y Claves SOL | `totp_activo` nace falso; el login solo lo pide si está activo | Una contraseña filtrada da acceso a certificados y credenciales | Exigir TOTP a maestro y administradores | Prueba: un maestro sin TOTP no entra o solo puede activarlo |
| AUD-08 | MEDIA | Reglas de boleta | `app/tributacion/domain/comprobante.py:109-130` | No se exige el documento del cliente en boletas de más de S/ 700 | La validación mira el tipo de comprobante y de documento, nunca el monto; RS 303-2018 (texto oficial) | Boleta de un banquete sin DNI: incumplimiento formal; rechazo u observación en producción: NV | Validar en el dominio y avisar en la caja | Pruebas: S/ 700.01 sin documento se rechaza localmente; S/ 700.00 pasa |
| AUD-09 | MEDIA | Rendimiento y operación | `app/tributacion/emision.py:540`; `app/core/config.py:41, 49` | La venta espera a SUNAT dentro de la misma petición, hasta 20 s | `SUNAT_ESPERA = 20`; 200 hilos; BETA respondió de 181 a 396 ms | Con SUNAT lenta o caída, cada venta tarda hasta 20 s | Responder tras registrar y firmar, con espera corta, y terminar el envío en segundo plano | Con SUNAT simulada de 10 s, la caja recibe la boleta en menos de 3 s y el envío termina después |
| AUD-10 | MEDIA | Recuperación | `scripts/ensayo_restauracion.py`; `DESPLIEGUE.md` | Restauración e instalación limpia probadas solo en esta PC | Ensayo fiel de las 18:24 en una carpeta temporal de esta PC | El día que se pierda la PC, el procedimiento corre por primera vez | Ensayo en otra PC con la llave maestra guardada fuera, cronometrado | Acta con tiempos y el JSON de evidencia |
| AUD-11 | MEDIA | Calidad y entrega | `.github/workflows/calidad.yml`; `despliegue/minat_instalador.iss` | La CI nunca corrió; el instalador no se construyó; el `.exe` no tiene firma Authenticode | `gh run list` vacío; el workflow no está en `origin/main`; sin instalador en `dist/`; `Get-AuthenticodeSignature`: NotSigned | Ninguna barrera automática antes de publicar; SmartScreen advierte; sin desinstalador | Correr la CI (en un repo privado si el público no conviene); construir y probar el instalador; firmar `.exe` e instalador | Una corrida verde; instalador probado en una PC limpia (instalar, arrancar con Windows, desinstalar) |
| AUD-12 | MEDIA | Marco del piloto | `docs/PILOTO.md` secciones 1 y 8 | Faltan la respuesta escrita sobre PSE, los términos firmados y la tabla de soporte | Tabla de soporte en "(completar)" | Un incidente tributario no tiene responsable ni contacto | Completar antes de instalar | Documentos firmados y tabla llena |
| AUD-13 | MEDIA si aplica | Tributos | `app/tributacion/sunat/catalogos.py:116-121` | No hay ICBPER (tributo 7152, bolsas plásticas) | El catálogo tiene IGV, exonerado, inafecto y exportación | Si el negocio cobra bolsas, no puede emitir esa línea | Confirmar con el negocio; si cobra, implementar antes del piloto | XSD y BETA con una boleta que lleve bolsa |
| AUD-14 | BAJA | XSD local | `tests/test_xsd_oficial.py:38-40`; `schemas/ubl21/maindoc/` | Solo se valida localmente el XSD de Invoice | Un solo XSD en la carpeta | Un cambio que rompa la NC o el resumen se descubre recién en BETA | Agregar los XSD oficiales de CreditNote y SummaryDocuments | Pruebas nuevas en la suite |
| AUD-15 | BAJA | Documentos SUNAT | Ausencia en `app/tributacion` | No hay nota de débito ni comunicación de baja | Sin `DebitNote` ni `VoidedDocuments` | Para el negocio basta la NC tipo 01; otros rubros sí las necesitan | Agregarlas antes de vender a otros rubros | Pruebas y BETA |
| AUD-16 | BAJA | Cuentas | `app/api/routes/sesion.py` | No hay recuperación de contraseña | Sin ruta; la captura de la entrada no la ofrece | Un maestro sin contraseña depende del desarrollador | Reposición con código firmado, como la activación | Prueba del procedimiento |
| AUD-17 | BAJA | API | `app/api/routes/salon.py:26, 91`; `app/core/usuarios.py:81` | Límite de intentos solo en el login y en el enlace de equipos | Código | Un equipo de la red puede saturar la API | Límite por IP en escritura y emisión | Prueba que recibe 429 |
| AUD-18 | BAJA | Datos personales | `app/core/respaldo.py:216-224` | El espejo de XML y CDR en OneDrive va sin cifrar (decisión documentada) y contiene nombres y documentos de clientes | Comentario en el código; permisos verificados | Exposición si la cuenta se comparte o se compromete; transferencia fuera del país sin evaluar (NV) | Mantener los permisos; dejarlo en el contrato; revisarlo con un abogado | Cláusula en el contrato |
| AUD-19 | BAJA | Experiencia de usuario | `app/web/consola/index.html` | La consola no tiene título de página; la impresión no se probó con la impresora del negocio | Captura de las 18:32 con `document.title` vacío | Pestañas sin nombre; riesgo de ticket mal impreso el primer día | `<title>`; prueba de impresión real | Captura y ticket impreso |
| AUD-20 | BAJA para el piloto, MEDIA para vender | Adaptabilidad | `app/negocios/interfaces.py:45-80`; `app/main.py:157-176` | Existe una sola interfaz (`restaurante`) y `/local` monta una sola carpeta | Catálogo con una entrada | Vender a ferreterías, tiendas o servicios exige construir sus procesos (inventario, detracciones) | Sección I.4 | |
| AUD-21 | INFORMATIVO | Datos de desarrollo | `storage/` de la instalación de desarrollo | 2 XML reemplazados y 4 sin registro, todos de pruebas BETA del 27/10 | `verificar_integridad` y el ensayo | Ninguna si el piloto empieza con una instalación limpia | No copiar esta base al piloto | `revisar_produccion` y `verificar_integridad` limpios en la instalación del piloto |
| AUD-22 | INFORMATIVO | Proceso | | El auditor escribió parte del código auditado | Commits `57b8eaf`, `94add65` | Posible sesgo | Revisión independiente antes de producción general | |

## Anexo 2. Comandos y evidencia

| Comando | Resultado |
|---|---|
| `python -m scripts.auditar` (pip-audit 2.10.1, bandit 1.9.4, coverage 7.16.2) | 1053 aprobadas, 1 omitida, 3 deseleccionadas en 176.67 s; cobertura 93%; 81 paquetes sin avisos; bandit 0 altos, 0 medios, 33 bajos (10 justificados) en 19 512 líneas. Informe en `docs/analisis/analisis-2026-10-28.md` |
| Medición por etapa (script aislado, 200 repeticiones) | Tabla G.1 |
| `python -m scripts.medir_carga` | Tabla G.2. Informe en `docs/analisis/carga-2026-10-28.md` |
| `python -m scripts.ensayo_restauracion --sin-foto-nueva` | Restauración fiel, sin escribir una foto nueva en el respaldo; código 1 por hallazgos que ya tenía la original. Evidencia en `data/archivo/ensayos/restauracion-20261028-182446.json` |
| `python -m scripts.verificar_integridad` | 2 críticos conocidos (B001-1 y B001-2, pruebas del 27/10) |
| `python -m scripts.revisar_produccion` | "Nada grave". Avisos: ambiente beta, `APP_ENV` de desarrollo, depuración encendida, 21 boletas de prueba sin resumen |
| E2E del salón (dos contextos de Edge, MINAT aislado, SUNAT simulada) | Todo bien a las 18:39 |
| Prueba aislada del ciclo boleta-resumen (fixtures del repo, base temporal, SUNAT falsa) | 2 aprobadas, que reproducen AUD-03 |
| Capturas con Edge sin ventana (perfil temporal, sin sesión) | Entrada de la consola; selector de sede del POS en escritorio y a 412 px |
| Lectura del contenido del `.exe` (`PyInstaller.archive.readers.CArchiveReader`) | 1665 entradas, 457 de `interfaz/`, 415 de `interfaz/.git`; fuera de `.git`, ningún secreto |
| `curl` a `127.0.0.1:8000/local/...` | `.git/HEAD` 200, `.git/config` 200, listado de `objects/` 404 |
| `Get-AuthenticodeSignature` sobre el `.exe` | NotSigned |
| Consultas de solo lectura a `data/minat.db` | 21 boletas y 1 factura aceptadas en beta; 0 resúmenes; ambiente beta desde 2026-10-28 17:49:32 |
| Lectura de las constancias guardadas | 20 de BETA (agosto), 1 resumen rechazado con 2033 |
| WSDL de BETA | 200 en 0.458 s |
| `gh run list` | Sin ejecuciones |
| `git` | HEAD `94add65`, rama `minat-1.0`, 21 commits sin subir |

## Anexo 3. Fuentes normativas

- [RS 000003-2023/SUNAT](https://www.sunat.gob.pe/legislacion/superin/2023/000003-2023.pdf): plazo de envío de la factura (PDF oficial leído).
- [RS 114-2019/SUNAT](https://www.sunat.gob.pe/legislacion/superin/2019/114-2019.pdf): resumen diario o ejemplar de la boleta, y plazo de 5 días (PDF oficial, texto extraído).
- [RS 303-2018/SUNAT](https://www.sunat.gob.pe/legislacion/superin/2018/303-2018.pdf): documento del adquirente sobre S/ 700 (PDF oficial, texto extraído).
- [Orientación SUNAT: reducción del IGV para restaurantes, hoteles y alojamientos turísticos](https://orientacion.sunat.gob.pe/reduccion-del-igv-para-restaurantes-hoteles-y-alojamiento-turisticos-1) (página leída).
- [Orientación SUNAT: operatividad del SEE-Del Contribuyente](https://orientacion.sunat.gob.pe/3529-operatividad) (página leída).
- [Orientación SUNAT: resumen diario de boletas](https://orientacion.sunat.gob.pe/04-resumen-diario-boleta-de-venta-electronica) (vía buscador).
- [RS 287-2017/SUNAT](https://www.sunat.gob.pe/legislacion/superin/2017/287-2017.pdf): eliminación de la homologación del SEE-Del Contribuyente (vía buscador).
- [SUNAT, aliados PSE](https://cpe.sunat.gob.pe/aliados/pse), RS 199-2015/SUNAT y RS 108-2022/SUNAT (vía buscador).
- Bloqueadas para lectura automática (403): `emprender.sunat.gob.pe` y `cpe.sunat.gob.pe/sistema_emision/see_contribuyente`.

## Anexo 4. Lo que no se verificó

- Envíos a SUNAT BETA durante esta auditoría (sin autorización explícita) y cualquier contacto con producción.
- `getStatusCdr` y el resumen diario en producción.
- Si el SEE-Del Contribuyente exige comunicar el certificado del emisor a SUNAT, y el texto consolidado vigente de cada norma.
- La tasa de IGV que le corresponde al negocio.
- Restauración e instalación limpia en otra PC, arranque automático con Windows, desinstalación y actualización real de punta a punta.
- Impresión de tickets, recorrido visual de una venta y prueba con la cajera.
- Disco lleno, corrupción real de SQLite y comportamiento del POS con la PC de caja apagada.
- PostgreSQL en el central.
- Prueba de intrusión manual y medición de contraste y accesibilidad.
- Requisitos vigentes para PSE (ISO/IEC 27001) y protección de datos personales en el respaldo en la nube.
