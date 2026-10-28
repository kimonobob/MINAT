# Auditoría precomercial de MINAT

**Fecha de evaluación:** 28 de octubre de 2026  
**Versión declarada en el código:** 0.4.6  
**Rama:** minat-1.0  
**Commit:** 6aa4398b5f3218aeb56295d4b95d02e02118d5d9  
**Dictamen:** **NO APTO TODAVÍA** para emitir en un negocio real. La evidencia respalda uso de laboratorio y una siguiente ronda controlada de integración con SUNAT BETA.  
**Índice de preparación:** **55/100**. Es un índice de esta auditoría, no una probabilidad de éxito ni una certificación.

## Alcance y método

Se examinó el código del commit indicado más el estado de trabajo presente durante la auditoría. El repositorio tenía cambios de interfaz sin confirmar en app/web/consola/index.html y archivos nuevos de fuentes e identidad visual. No se modificó el producto; este informe es el único artefacto nuevo de la auditoría. Las pruebas se ejecutaron sobre ese estado de trabajo.

Se revisaron los módulos FastAPI, SQLAlchemy, tributación, XML/CDR, seguridad, respaldos, restauración, configuración y despliegue; se consultaron el informe PDF aportado y fuentes oficiales de SUNAT y OWASP. No se abrieron archivos .env, bases de datos, directorios de datos de negocios, almacenes locales ni llaves privadas. No se enviaron documentos a SUNAT BETA ni a producción, y no se usaron credenciales reales. No se ejecutó scripts/revisar_produccion.py ni se restauró sobre datos instalados, porque esas operaciones pueden acceder o modificar la instalación real.

La evaluación de seguridad es una revisión de código y configuración, no una prueba de penetración ni una auditoría formal contra OWASP ASVS. No se contó con pip-audit, Bandit ni cobertura de pruebas. La interfaz se revisó en código y por respuestas HTTP; no se pudo capturar ni probar visualmente el flujo autenticado. No se verificó una instalación limpia de Windows, periféricos, certificados reales ni un entorno de cliente.

## A. Resumen ejecutivo

MINAT es una aplicación local cliente-servidor construida como monolito modular. Su implementación tributaria y la disciplina de pruebas son más completas que las de un prototipo: hay firma y empaquetado, lectura de CDR, control transaccional de correlativos, idempotencia para emisiones simultáneas, reintentos, aislamiento por negocio y restauración probada en datos temporales. La suite local terminó con **837 aprobadas, 1 omitida, 3 excluidas y 0 fallidas**.

Eso demuestra consistencia en laboratorio; no demuestra que una emisión real esté lista para las operaciones de un chifa. El bloqueo operativo más claro es que el ejecutable de escritorio escucha por defecto en todas las interfaces de red, mientras el entorno de configuración de ejemplo mantiene APP_ENV=development. La comunicación de caja, credenciales de sesión y claves de API puede viajar por HTTP sin cifrado en la red del local; además la cookie no lleva Secure en ese modo. La recomendación es no conectar tablets ni cajas a ese valor predeterminado.

También se puede iniciar MINAT sin respaldo configurado: el servicio avisa, pero sigue funcionando, y el lanzador de escritorio no ejecuta la barrera de preparación que sí usa el instalador de tarea programada. No se inspeccionó la configuración de una instalación real, por lo que se desconoce si tiene respaldo y si una restauración real sería viable. Para facturación no basta con que existan scripts de respaldo: hay que configurar un destino separado, proteger los archivos y demostrar una restauración en otra ruta y equipo.

Por último, esta auditoría no envió nada a BETA ni a producción. Tres pruebas reales de BETA están separadas por marcador y se excluyen de pytest por defecto. No hay evidencia obtenida aquí de recepción, aceptación, consulta de CDR y conciliación de comprobantes reales con las credenciales y certificado que se usarán en el primer local. Por ello el sistema puede avanzar a integración BETA controlada, pero todavía no se recomienda emitir comprobantes reales.

### Niveles de madurez

| Nivel | Dictamen |
|---|---|
| Laboratorio local con simulación y pruebas | **Sí, respaldado** por la suite y las pruebas aisladas ejecutadas. |
| Integración con SUNAT BETA | **Siguiente etapa razonable**, con credenciales de prueba, pocos documentos autorizados y observación manual. No se ejecutó en esta auditoría. |
| Piloto supervisado con comprobantes reales | **No por ahora**: faltan transporte seguro en la red del local, respaldo y restauración demostrados, y validación tributaria operacional con el emisor real. |
| Producción comercial general | **No**: faltan barreras de instalación, soporte y continuidad, evidencia real de flujos, más cobertura de tipos de documento y auditoría de seguridad formal. |
| SaaS para 100 empresas | **No**: el runtime está orientado a instalación local; los reintentos y respaldos viven dentro del proceso y sus candados son locales a ese proceso. No se probó PostgreSQL ni operación con múltiples nodos. |

## B. Porcentaje de preparación

Los puntos se otorgan según evidencia examinada. Una función documentada pero no ejercitada en la configuración real obtiene crédito parcial. La ausencia de medición o de una prueba necesaria no se interpreta como aprobación.

| Área | Obtenido | Máximo | Evidencia y razón | Confianza |
|---|---:|---:|---|---|
| Cumplimiento e integración SUNAT | 11 | 25 | Hay motor decimal, UBL, firma, CDR, resumen/ticket y reintento probados localmente. No hubo BETA en vivo ni CDR real; faltan tipos de documento y condiciones comerciales. | Media |
| Seguridad | 9 | 20 | Scrypt, sesiones, segundo factor opcional, autorización por negocio, cifrado de secretos y defensas XML. Reduce la nota el HTTP LAN de fábrica, archivos de respaldo sin cifrado de archivo y ausencia de auditoría ASVS/pentest. | Media |
| Integridad de datos y recuperación | 11 | 15 | WAL, claves foráneas, unicidad, correlativos atómicos y ensayos de restauración aislados. Se descuenta que el respaldo está desactivado por defecto y no se validó una instalación real. | Media-alta |
| Arquitectura y mantenibilidad | 8 | 10 | Módulos de dominio, API, persistencia y presentación identificables; apropiado como monolito local. No hay cola duradera ni evidencia de runtime distribuido. | Media-alta |
| Pruebas y calidad | 8 | 10 | 837 pruebas aprobadas; Ruff, formato y dependencias instaladas sin inconsistencias. No se midió cobertura ni se ejecutó análisis CVE/SAST ni BETA real. | Alta para los comandos ejecutados |
| Continuidad operativa | 4 | 10 | Reintentos y herramientas de respaldo/restauración existen. Faltan destino obligatorio, objetivo RPO/RTO aprobado, ensayo en sitio y procedimiento confirmado de contingencia. | Media-baja |
| Experiencia de usuario | 2 | 5 | Rutas estáticas responden; hay interfaces para consola y caja. No se probó un cajero real ni se hizo verificación visual y de accesibilidad. | Baja |
| Instalación, soporte y comercialización | 2 | 5 | Existen instalador, activación, actualización firmada y licencia. No se verificó un alta de cliente de principio a fin y el requisito de licencia está apagado por defecto. | Baja-media |
| **Total** | **55** | **100** | **Índice de preparación de esta auditoría.** Los bloqueadores prevalecen sobre la suma. | **Media** |

## C. Arquitectura real

MINAT es un **monolito modular local**, no un conjunto de microservicios. FastAPI sirve interfaces estáticas y API; SQLAlchemy accede a SQLite por defecto. El ejecutable de escritorio inicia el servicio y la ventana local. Las tablets/cajas pueden conectarse al mismo equipo por la red local. Las emisiones llaman SOAP a SUNAT durante la petición HTTP. Las tareas de reintento, respaldo y reporte opcional a MINAT Central viven dentro del proceso web.

~~~mermaid
flowchart LR
    U[Consola / navegador del dueño] -->|HTTP en el equipo o LAN| API[FastAPI + Uvicorn]
    C[Caja / tablet / POS] -->|HTTP en el equipo o LAN| API
    DW[Ejecutable Windows + PyWebView] --> API
    API --> WEB[HTML y JavaScript: consola, caja, central, marca]
    API --> POS[POS opcional servido en /local]
    API --> DOM[Reglas de negocio y tributación]
    DOM --> ORM[SQLAlchemy]
    ORM --> DB[(SQLite local · WAL)]
    DOM --> FS[XML firmados, CDR, certificados y tickets en disco]
    DOM -->|HTTPS SOAP · depende de internet| SUNAT[Servicios SUNAT]
    API --> JOBS[Reintentos y respaldos dentro del proceso]
    JOBS --> DB
    JOBS --> FS
    API -. configuración opcional .-> CENTRAL[MINAT Central]
    API -. consultas configuradas .-> EXT[Servicios externos de RUC / DNI / cambio]
~~~

**Flujo de emisión:** el POS envía una solicitud a la API; el backend valida el negocio y la solicitud, calcula importes, reserva el correlativo, genera XML, firma y empaqueta; registra el comprobante pendiente antes de hablar con SUNAT; interpreta la respuesta y guarda CDR o deja el pendiente para reintento. Esta escritura previa reduce la posibilidad de perder del registro una emisión que SUNAT sí recibió.

**Dependencias de internet:** el envío y consulta de CPE dependen de SUNAT y de conectividad; consultas auxiliares de identidad o cambio dependen de los proveedores configurados. La pantalla puede seguir sirviéndose en la red local si internet falla, pero eso no equivale a autorización para emitir como aceptado ni a una contingencia tributaria implementada. El proceso que alberga API, SQLite y archivos es un punto único de falla del local. Al apagarse, las cajas pierden ese servicio; al volver a arrancar, las tareas se reinician con la aplicación.

**Mantenibilidad y concurrencia local:** los módulos de tributación, negocios, sesión, respaldos y central están separados en código. SQLite activa foreign_keys y WAL. La reserva del número se hace con una sentencia UPDATE ... RETURNING, y la emisión usa una reserva idempotente por negocio/referencia externa. Las restricciones únicas protegen la numeración. En las pruebas locales esto manejó solicitudes concurrentes. La interfaz de MINAT es HTML/JavaScript estático con soporte propio; no se encontró una aplicación React en estas pantallas, pese a que el informe anterior la describe así.

**Límites de escala:** el acceso a SUNAT es síncrono dentro de la petición; una dependencia lenta ocupa capacidad del servidor. Una cola duradera permitiría separar caja y transporte tributario con estados operativos más claros. Cada worker web arrancaría sus tareas de fondo y los candados de reintento están en memoria del proceso; el despliegue con varios workers/nodos requiere mover esas tareas a un coordinador durable. Para varias sucursales no hay evidencia de sincronización de inventario/ventas; el diseño actual es una instalación con base de datos local. PostgreSQL está contemplado por configuración, pero no se probó en esta auditoría.

## D. Seguridad

### Controles comprobados en código

- Las contraseñas se almacenan con scrypt, sal aleatoria y comparación constante. Se bloquea la cuenta después de cinco fallos por quince minutos; MFA TOTP está disponible para cuentas que lo habilitan.
- Las sesiones usan cookie HttpOnly, SameSite=Strict y duración limitada. En el modo de desarrollo predeterminado falta el atributo Secure.
- Los endpoints de negocio derivan el ámbito del negocio autenticado; la clave de API se almacena como huella y las restricciones de consultas se revisan por negocio. La suite incluye pruebas de aislamiento.
- Los campos secretos se cifran con la llave maestra; las pruebas contemplan que un respaldo sin esa llave no basta para descifrar secretos.
- XML entrante pasa por lector seguro y hay pruebas frente a XXE. La firma del XML, el hash de firma y la verificación de integridad se cubren con pruebas.
- La app restringe métodos y cabeceras CORS a necesidades declaradas y a orígenes locales configurados. No es una política de autenticación; cada ruta sensible debe seguir validando autorización.

### Hallazgo de riesgo alto

despliegue/escritorio_app.py:253 inicia Uvicorn en 0.0.0.0 salvo que se configure MINAT_SOLO_LOCAL. El ejemplo .env.example:2 configura APP_ENV=development; app/api/routes/sesion.py:94-104 desactiva Secure en ese modo y app/main.py:79-85 expone documentación OpenAPI. En una instalación limpia de ejemplo, el servidor permite que otras máquinas de la LAN alcancen el login y la API mediante HTTP plano. HTTP no cifra la cookie de sesión, la clave de API ni las credenciales de autenticación durante el transporte. Tener contraseña no protege frente a captura del tráfico en una red comprometida.

**Mitigación previa al piloto:** usar HTTPS terminado por una configuración mantenida y comprobada, o enlazar a 127.0.0.1 si ninguna tablet necesita acceso; hacer explícito el perfil de producción, exigir cookie segura y ocultar OpenAPI en instalaciones de cliente. No usar 0.0.0.0 más HTTP como configuración para el local.

### Otros riesgos y límites

- Los respaldos contienen base, XML/CDR y certificados; el proceso los comprime y copia, pero no cifra el archivo de respaldo completo. Hay datos personales y tributarios y puede haber material de certificados. Deben guardarse con ACL restringida y cifrado en el destino, con custodia separada de la llave maestra.
- No se leyó .env ni llaves/certificados reales. El escaneo de texto de archivos rastreados no detectó marcadores conocidos de llaves privadas ni tokens comunes, salvo un marcador ilustrativo en documentación; no sustituye a un análisis completo de secretos/historia Git.
- No se ejecutó un análisis de CVE de dependencias, SAST, escaneo de contenedores ni pentest. pip check confirma consistencia del entorno instalado, no ausencia de vulnerabilidades.
- La revisión manual consideró OWASP ASVS 5.0 y Top 10 2025 como referencias, pero no completó una lista de control ni una certificación. Las áreas de gestión de secretos, exposición de datos, configuración y dependencia de red merecen especial atención.

Referencias: [OWASP ASVS](https://asvs.owasp.org/) y [OWASP Top 10](https://owasp.org/projects/top-ten?lang=en).

## E. SUNAT

### Lo encontrado

- El cálculo monetario central usa Decimal, rechaza entradas float, centraliza el redondeo y dispone de pruebas para totales y afectaciones. Se modelan operaciones gravadas, exoneradas, inafectas y exportación; eso demuestra capacidad de cálculo, no que se haya verificado el régimen tributario completo de un cliente.
- Hay XML UBL, firma digital, empaquetado ZIP y pruebas contra XSD. Las pruebas del XSD documentan que usan una firma ficticia de estructura para validar el esquema; eso no reemplaza verificar el certificado y la aceptación del servicio.
- El lector de CDR distingue aceptado, aceptado con observaciones y rechazado. Los resúmenes diarios usan flujo asíncrono con ticket y consulta posterior. Rechazos no definitivos quedan pendientes; en producción el reintento intenta consultar primero el CDR y después reenviar si corresponde.
- Correlativos de comprobante y resumen se reservan antes del envío; la concurrencia por una referencia repetida se protege con tabla de emisión en curso y clave única.
- Hay configuración separada para simulación, BETA y producción; producción requiere SUNAT_ENV=produccion y SUNAT_ALLOW_PRODUCTION=true. No se probó ni cambió esa configuración.

### Alcance tributario implementado

El enum de tipos incluye factura 01, boleta 03 y nota de crédito 07. No incluye nota de débito 08 ni comunicación de baja. El enum de forma de pago implementa solo contado; la factura al crédito y su cronograma de cuotas no están modelados. El catálogo de interfaces tiene una entrada: restaurante. El motor de comprobantes puede servir a un chifa con reglas sencillas, pero no acredita una solución terminada para ferretería, tienda o servicios.

La lógica local configura el vencimiento del resumen diario de boletas a siete días calendario. SUNAT publica el envío el día de emisión o hasta el séptimo día calendario siguiente para el resumen diario ([guía oficial](https://orientacion.sunat.gob.pe/04-resumen-diario-boleta-de-venta-electronica)). SUNAT también publica un plazo de hasta tres días calendario contados desde la fecha de emisión para facturas electrónicas ([preguntas frecuentes de CPE](https://cpe.sunat.gob.pe/informacion_general/preguntas_frecuentes)). En esta auditoría se verificó la constante y alertas del resumen; no se comprobó una regla operacional equivalente que garantice la entrega de facturas dentro del plazo si el local queda desconectado o el reintento permanece pendiente.

### BETA, producción y fuerza de la evidencia

Durante esta auditoría **no se hicieron solicitudes a BETA ni a producción**. Pytest excluye los tres casos beta por configuración normal (pyproject.toml:7-12); se confirmó su recolección sin ejecutarlos. El informe previo menciona corridas pasadas, pero se trataron como antecedente y no como evidencia reproducida.

La guía oficial distingue los servicios de BETA de los servicios productivos y lista los servicios web disponibles ([guías y servicios web de SUNAT](https://orientacion.sunat.gob.pe/guias-manuales-y-servicios-web)). El código trae endpoints SOAP de envío y consulta, pero no se obtuvo durante esta auditoría una respuesta real, un ticket, un CDR ni una conciliación con un emisor configurado.

En el envío inicial se parsea la constancia y se registra su estado. La ruta de reintento sí compara la referencia CDR con el comprobante pendiente; esa comprobación no está igualmente centralizada en la ruta inicial y la validación observada compara serie/número, no una identidad completa de RUC/tipo/serie/número. Es una defensa a completar antes de considerar probado el estado tributario reportado por la aplicación.

La prueba real de BETA debe ser una etapa posterior, con autorización y credenciales de prueba, pocas solicitudes y un registro de los XML, tickets y CDR anonimizados. Para producción, antes de cualquier emisión hay que verificar certificado, clave SOL, serie, alta del emisor, permisos, contingencia y conciliación de los documentos recibidos. Las pruebas BETA no son homologación ni cumplimiento legal.

**PSE:** vender un programa instalable no prueba por sí solo que el proveedor sea un PSE. Si MINAT evoluciona a operar de forma centralizada emitiendo en nombre de terceros o prestando servicios comprendidos por esa figura, se debe revisar la clasificación legal, requisitos y acreditación aplicables con asesoría local y las reglas vigentes de SUNAT. SUNAT explica la figura y su acreditación en su [página oficial de PSE](https://cpe.sunat.gob.pe/aliados/pse).

## F. Base de datos, integridad y recuperación

SQLite está configurado con WAL y claves foráneas. Hay índices únicos para negocio/tipo/serie/número y para referencias externas; el correlativo se reserva mediante actualización atómica. El diseño guarda la fila pendiente antes de llamar a SUNAT para poder recuperar el caso en que la respuesta se pierda. La suite cubrió emisión simultánea y restauración desde respaldos temporales; el ensayo restaura base y archivos a otra ruta y comprueba que se puede seguir emitiendo con el correlativo siguiente.

El respaldo es SQLite consistente mediante la API de backup de SQLite e integrity_check; incluye espejo de XML/CDR y certificados. Pero MINAT_RESPALDO_RUTA está vacío por defecto y la ronda solo arranca si hay ruta y minutos configurados. Sin destino, la aplicación registra un aviso y continúa. Los respaldos son locales al negocio y pueden perderse junto con el equipo si se apunta a otra carpeta del mismo disco. La copia cada 60 minutos, cuando se habilita, da una ventana potencial de pérdida de base de hasta esa periodicidad; los XML/CDR salen al espejo cuando se generan, sujeto a que el espejo esté configurado.

Hay dos caminos de inicio: el instalador de servicio/tarea programada llama a scripts.revisar_produccion; el ejecutable de escritorio llama a crear_tablas() y arranca, pero no se observó que ejecute esa barrera. crear_tablas() añade tablas y columnas faltantes de forma limitada; no reemplaza Alembic para renombres, rellenos o cambios complejos. Es necesario probar actualización desde cada versión que se venda.

No se puede restaurar si faltan el respaldo, el certificado o la llave maestra correspondiente. La llave no debe viajar dentro del mismo respaldo sin protección; debe existir un procedimiento de recuperación segura separado. No se probó corrupción ni disco lleno en una base real. El código no ofrece alta disponibilidad: SQLite, archivos y proceso residen en el equipo local.

## G. Rendimiento y concurrencia

Se hizo una prueba sintética local, aislada y sin red externa. Usa TestClient/ASGI, SQLite temporal, certificado de prueba nuevo y ambiente simulado; cada solicitud generó y firmó un comprobante distinto y pasó por el registro local. Se ejecutaron tres rondas por nivel, un total de 57 solicitudes. Equipo: Windows, Python 3.10.10, 16 procesadores lógicos. No se midieron RAM/CPU del proceso.

| Solicitudes simultáneas simuladas | Operaciones | p50 | p95 | p99 | Errores |
|---:|---:|---:|---:|---:|---:|
| 1 | 3 | 50.9 ms | 120.1 ms | 120.1 ms | 0 |
| 3 | 9 | 142.1 ms | 160.6 ms | 160.6 ms | 0 |
| 5 | 15 | 235.1 ms | 395.9 ms | 405.2 ms | 0 |
| 10 | 30 | 583.7 ms | 835.5 ms | 1,007.0 ms | 0 |

Los percentiles de muestras pequeñas son orientativos. La prueba no incluyó Uvicorn sobre TCP, impresora, datos reales, latencia de SUNAT, espera SOAP, prueba prolongada, recuperación de caída, carga sostenida ni medición de CPU/RAM. No es un compromiso de capacidad ni una predicción de 100 empresas. El envío real espera al servicio externo dentro de la petición; el timeout configurado es 20 s. Una cola persistente reduciría el tiempo en caja y permitiría reanudar trabajo tras reinicios.

## H. Experiencia de usuario

En el servicio local ya activo, las solicitudes GET de la raíz, health y páginas estáticas de consola, caja, central y marca respondieron 200. Esto verifica que el servidor entrega recursos; no verifica ingreso, autorización, venta, ticket, lectura táctil ni impresión. No se inspeccionaron pantallas autenticadas ni datos de negocios.

El código ofrece vistas separadas para consola y caja; no se pudo validar jerarquía, legibilidad, tiempo de venta, errores o accesibilidad con un operador. El estado actual del archivo de consola declara Poppins global y una paleta distinta de la petición previa de Montserrat/Space Indigo; es una inconsistencia de identidad comprobable en el código de trabajo, no un juicio visual de pantallas renderizadas.

**Antes del piloto:** recorrer el flujo con un cajero y un dueño en la resolución del equipo objetivo; medir tiempo desde la búsqueda del producto hasta la entrega del comprobante; probar teclado/táctil, cancelación, duplicado, rechazo, pérdida de internet, reimpresión y lectura clara de estados. Confirmar con una ticketera instalada.

## I. Instalación y comercialización

Hay un ejecutable Windows, código de instalación Inno Setup, arranque automático para la tarea programada, activación firmada, módulo de licencias y actualizaciones cuyo paquete se verifica con clave pública. También hay revisión de salud para el camino de instalación de Windows/Linux. No se validó el artefacto empaquetado, firma Authenticode, actualización y reversión en una máquina limpia, desinstalación, recuperación en otro equipo ni proceso de soporte.

MINAT_EXIGIR_LICENCIA está en falso por defecto, y la emisión no exige entonces una suscripción vigente. Esto es válido para pruebas, pero debe convertirse en una decisión explícita de perfil comercial antes de cobrar. La verificación offline de licencia usa la fecha del equipo, por lo que la alteración del reloj es una limitación reconocida del modelo. La restauración en otro equipo necesita también certificado y llave maestra gestionados de manera segura.

Un producto comercial requiere un dueño de soporte, canales de escalamiento, horario, exportación de datos comprobada, política de actualización, retención y recuperación. Esos procedimientos no se validaron como servicio. Si se ofrece operación gestionada a varios RUC, confirmar la implicancia normativa del modelo y si corresponde una figura PSE; no atribuir acreditación por el solo hecho de emitir XML desde el software.

## J. Bloqueadores para el primer piloto real

1. **Transporte LAN inseguro por defecto (alto):** no conectar tablets/cajas a la configuración de escritorio de fábrica. Definir perfil de producción, HTTPS o loopback, cookie segura y superficie de administración.
2. **Recuperación no garantizada (alto):** configurar un respaldo fuera del equipo, con cifrado/ACL, alerta de fallo y restauración ensayada. El escritorio no impone la barrera de salud del instalador de tarea programada.
3. **Flujo de SUNAT no verificado con emisor real (alto de preparación):** realizar primero pruebas BETA autorizadas; validar envío, ticket, consulta CDR, observaciones, rechazo, reintento y conciliación. Solo después definir y supervisar el primer comprobante productivo.
4. **Contingencia del negocio no definida:** acordar qué se hace si se cae internet/SUNAT, quién revisa pendientes y vencimientos, cómo se evita dar por aceptado algo que sigue pendiente y cómo se conserva evidencia.
5. **Revisión de instalación real pendiente:** validar certificado, clave SOL, series, permisos de carpeta y restaura en el equipo que operará el chifa, sin copiar secretos al informe.

No se identificó vulnerabilidad crítica explotable durante esta revisión estática. La falta de una crítica no elimina los bloqueos anteriores ni equivale a certificación.

## K. Plan de corrección

Estimaciones en días hábiles de ingeniería; dependen de pruebas con el emisor y equipo del cliente.

| Prioridad | Acción | Dependencia | Impacto | Esfuerzo | Evidencia de cierre |
|---|---|---|---|---:|---|
| P0 | Establecer perfil de escritorio seguro: loopback o HTTPS documentado; APP_ENV=production, cookie Secure, docs apagados, firewall y prueba de captura/configuración. | Definir si se usarán tablets por LAN y certificado TLS. | Evita exposición de claves y sesiones en red local. | 1–3 días | Prueba desde equipo autorizado y no autorizado; captura HTTP demuestra TLS; cookie y OpenAPI correctos. |
| P0 | Convertir destino/estado de respaldo en condición de habilitación; cifrar el destino, monitorear antigüedad/error y documentar llave maestra fuera del respaldo. | Seleccionar almacenamiento separado y responsable. | Reduce pérdida de ventas/documentos y facilita recuperación. | 2–4 días | Ensayo completo en segundo directorio/equipo, integridad verificada, tiempos y pérdida máxima medidos. |
| P0 | Endurecer verificación de CDR en envío inicial y reintento: RUC, tipo, serie, número, código/resultado; no permitir vacío como coincidencia salvo contrato oficial explícito. | Fixtures oficiales y documentación de respuesta SUNAT. | Evita estado local atribuido a un CDR incorrecto. | 1–2 días | Pruebas para CDR válido, CDR de otro emisor/documento, campos ausentes y observaciones. |
| P0 | Ejecutar integración BETA mínima y levantar expediente del flujo para el RUC de prueba. | Autorización expresa y credenciales/certificado BETA separados. | Confirma SOAP, firma, ticket, CDR, reintento y correlación con el servicio externo. | 1–2 días más espera externa | Evidencia con fechas, códigos, ticket/CDR y conciliación, sin credenciales. |
| P0 | Definir guía de operación y contingencia del primer local: pendientes, falta de internet, SUNAT no disponible, vencimientos, certificado y recuperación. | Dueño de negocio y soporte MINAT. | Reduce errores de operación y vencimientos tributarios. | 1–2 días | Simulacro con cajero/dueño y registro de responsabilidades. |
| P1 | Probar actualización desde una base de cada versión y separar migración asistida de create_all de desarrollo. | Inventario de versiones desplegadas. | Evita romper instalaciones y registros al actualizar. | 2–5 días | Prueba de upgrade y rollback con respaldos temporales y datos preservados. |
| P1 | Añadir cola persistente de emisión/reintento y coordinar trabajadores fuera del proceso para despliegues con más de un worker. | Definir volumen y SLA. | Mejora respuesta en caja y evita tareas duplicadas al escalar. | 1–3 semanas | Caída/reinicio controlado y prueba multiworker en entorno aislado. |
| P1 | Ejecutar auditoría de dependencias/secretos, lista OWASP ASVS enfocada, y prueba de aislamiento/autorización con escenarios IDOR/BOLA. | Herramientas y entorno aislado. | Evidencia de seguridad reproducible. | 3–5 días | Reportes de herramientas, amenazas resueltas y pruebas automatizadas. |
| P1 | Prueba de usuario y periféricos en una caja real; alinear tipografía/paleta con la identidad aprobada. | Acceso a equipo de operación y cajero. | Reduce errores de venta y soporte durante el piloto. | 2–4 días | Recorridos observados, tiempos, checklist de accesibilidad e impresión. |
| P2 | Ampliar catálogo de rubros y flujos según demanda; valorar nota de débito, bajas y venta al crédito. | Requisitos tributarios/operativos por rubro. | Hace viable la promesa multi-rubro. | Por definir | Especificación por sector y pruebas de negocio/SUNAT para cada documento. |

## L. Roadmap

### Para probar en un primer chifa

1. Corregir los valores de red y modo producción; no usar HTTP en LAN.
2. Configurar certificado y credenciales del ambiente BETA y probar emisión/boleta, resumen diario, ticket, CDR, rechazo y reintento con poca carga.
3. Configurar respaldos separados, cifrado/ACL y ensayo de restauración.
4. Confirmar requisitos tributarios particulares del local, series, punto de emisión, leyendas, afectaciones y flujo de nota de crédito.
5. Ensayar operación con cajero: impresión, duplicado, desconexión, reintento, alertas y conciliación diaria.
6. Después de evidencia BETA y aprobación operativa, planificar un piloto real supervisado con comprobantes de valor real y autorización explícita del propietario. Definir el procedimiento antes de emitir.

### Para producción comercial general

- Hacer cumplir el perfil seguro, respaldos y revisión de preparación desde toda vía de instalación.
- Validar con el servicio real cada documento y proceso tributario que se venda, incluyendo mantenimiento de plazos y monitoreo de CDR pendientes.
- Añadir procedimientos, telemetría sin datos sensibles, soporte, recuperación de credenciales/certificados y actualización segura.
- Completar revisión de seguridad, protección de respaldos y pruebas de actualización.
- Acordar límites y matriz de compatibilidad de impresoras, Windows, red y antivirus.
- No anunciar cobertura universal de obligaciones tributarias; publicar los tipos de documento y modalidades efectivamente soportados.

### Para 100 empresas

- Diseñar identidad y autorización multiempresa con pruebas continuas de aislamiento; migrar y probar PostgreSQL bajo carga.
- Separar trabajos tributarios, reintentos y respaldos a una cola durable con exclusión distribuida.
- Definir despliegues escalables, migraciones versionadas, observabilidad, guardias, recuperación regional y objetivos RPO/RTO.
- Resolver almacenamiento y retención documental, cifrado, rotación de llaves, acceso a certificados y eliminación/portabilidad de datos.
- Confirmar responsabilidades legales del modelo alojado y la eventual categoría PSE con asesoría competente.
- Crear paquetes funcionales reales por rubro; actualmente solo está catalogada la interfaz restaurante.

## M. Dictamen final

**Clasificación: NO APTO TODAVÍA.**

MINAT está preparado para continuar la validación en laboratorio y avanzar a una prueba controlada en SUNAT BETA. La evidencia actual no justifica instalarlo para emitir comprobantes reales. El código demuestra controles valiosos de integridad y reintentos, pero el perfil de escritorio en red es inseguro por defecto y la continuidad depende de que alguien configure y pruebe el respaldo. No se reprodujo la integración BETA y no se comprobó producción, por lo que no hay base para afirmar que el primer cliente recibirá y podrá conciliar sus comprobantes correctamente.

El dictamen no afirma que el motor tributario esté fallando. Distingue entre implementaciones y pruebas locales, interacciones anteriores documentadas y evidencia externa reproducida. La brecha que queda es operacional y de comprobación tributaria, además de corregir controles de instalación.

### Registro de hallazgos

| ID | Severidad | Componente | Archivo y líneas | Descripción y evidencia | Consecuencia | Recomendación | Prueba de cierre |
|---|---|---|---|---|---|---|---|
| MIN-01 | **ALTO** | Transporte / sesiones | despliegue/escritorio_app.py:253; app/core/config.py:14; .env.example:2; app/api/routes/sesion.py:94-104; app/main.py:79-85 | El escritorio escucha en 0.0.0.0 salvo variable explícita; el perfil de ejemplo es desarrollo, sin cookie Secure y con OpenAPI publicado. | Captura de contraseñas, cookies/tokens y solicitudes API desde una red local hostil; superficie técnica expuesta. | Perfil de cliente cerrado por defecto, HTTPS para LAN, cookie Secure y documentación deshabilitada. | Escaneo de interfaces, captura de tráfico, prueba de cookie y OpenAPI en perfil instalado. |
| MIN-02 | **ALTO** | Continuidad / respaldos | app/core/config.py:176-194; app/core/respaldo.py:106-125, 564-585; despliegue/escritorio_app.py:230-233; despliegue/instalar_windows.ps1:43-51 | La ruta de respaldo está vacía por defecto. El proceso avisa y sigue; la revisión previa solo está integrada al camino de tarea programada, no al arranque del ejecutable de escritorio. | Pérdida de ventas, numeración, registros, XML/CDR y posibilidad de no recuperar la operación tras falla del equipo. | Exigir destino externo, alertas y ensayo de restauración antes de habilitar emisión. Cifrar destino y restringir acceso. | Simular pérdida del equipo y restaurar en máquina/ruta independiente con conciliación total. |
| MIN-03 | **ALTO · bloqueo de preparación** | Integración SUNAT | tests/test_beta_real.py; pyproject.toml:7-12; app/tributacion/emision.py:450-573 | Tres pruebas BETA están excluidas del comando ordinario; ninguna solicitud real fue enviada en esta auditoría. No existe evidencia reproducida de aceptación con credenciales/certificado del primer cliente. | Una diferencia de credenciales, certificado, endpoint o respuesta puede dejar comprobantes pendientes/rechazados y al negocio sin una rutina validada. | Completar expediente de BETA antes de planear un piloto productivo; no mezclar BETA con producción. | Envío autorizado de pocos documentos, consulta de CDR/ticket y conciliación verificable. |
| MIN-04 | **MEDIO** | Identidad del CDR en reintentos | app/tributacion/reintento.py:181-229; app/tributacion/sunat/cdr.py:126-132 | La función de correlación usada en reintentos acepta una referencia vacía y, si existe, compara serie y número pero no el RUC y tipo completos. | Una respuesta anómala o mal asociada podría dejar un estado local incorrecto. | Hacer que la comprobación del CDR exija una identidad completa y auditable conforme al contrato SUNAT. | Fixtures de CDR de otro RUC, documento, tipo, campos faltantes y CDR válido; comprobar que no cambian a aceptado. |
| MIN-05 | **MEDIO** | Confidencialidad del respaldo | app/core/respaldo.py:170-183, 230-250, 381-444 | La base se comprime y se copian los archivos al espejo; el código no cifra el archivo de respaldo completo. XML y CDR contienen datos personales y tributarios. | Quien obtenga la carpeta de respaldo puede leer datos, aunque algunos secretos de base estén cifrados. | Cifrar en reposo, proteger ACL, separar destinos y gestionar llave de recuperación fuera de la copia. | Recuperación con copia cifrada, prueba de acceso no autorizado y ejercicio documentado de rotación de llave. |
| MIN-06 | **MEDIO** | Cobertura tributaria/comercial | app/tributacion/domain/enums.py:4-14, 86-96; app/negocios/interfaces.py:44-52 | Solo hay 01/03/07, solo pago contado y una interfaz restaurante. | Ferretería/tienda/servicios y casos con nota débito, baja o venta al crédito no están cubiertos como producto general. | Delimitar la primera oferta al flujo verificado; desarrollar módulos por requisitos y tipos faltantes. | Matriz de requisitos tributarios y pruebas funcionales con cada rubro objetivo. |
| MIN-07 | **MEDIO** | CDR inicial / estado fiscal | app/tributacion/emision.py:533-572; app/tributacion/reintento.py:181-229 | La ruta de emisión inicial no aplica la misma comprobación defensiva del CDR que el reintento. | Estado registrado con evidencia insuficientemente correlacionada bajo respuestas anómalas. | Aplicar verificación de identidad del CDR en todas las transiciones de estado. | Pruebas automatizadas de CDR cruzado y reconciliación con operación BETA. |
| MIN-08 | **MEDIO · escala** | Tareas de fondo | app/main.py:63-67; app/tributacion/reintento.py:272-295; app/core/respaldo.py:522-561 | Reintento/respaldo arrancan dentro de la aplicación; candados de reintento viven en memoria del proceso. | Varios workers/nodos pueden duplicar rondas y no comparten exclusión. | Mantener un único worker hasta cambiar a cola/planificador y candado distribuido. | Prueba con varios workers que verifique una única ronda/reintento. |
| MIN-09 | **MEDIO** | Licencia | app/core/config.py:216-221; app/tributacion/emision.py:245-248 | La aplicación no exige licencia vigente por defecto. | Si se comercializa con suscripción, el control de renovación puede no aplicarse por configuración. | Hacer que el perfil comercial requiera licencia y reportar explícitamente el modo de prueba. | Pruebas de alta, renovación, vencimiento, gracia, exportación y cambio de equipo. |
| MIN-10 | **BAJO** | Interfaz / identidad visual | app/web/consola/index.html:13-39 (cambios locales) | El código actual fija Poppins y paleta azul/gris distinta de la identidad Montserrat/Space Indigo solicitada previamente. La auditoría no vio la pantalla renderizada. | Inconsistencia de marca y riesgo de que el cambio tipográfico alcance todos los elementos. | Alinear tokens y tipografía en una revisión visual aprobada. | Capturas de consola, caja y móvil en resoluciones objetivo más comprobación de contraste. |
| MIN-11 | **MEDIO · evidencia insuficiente** | Seguridad de dependencias | requirements-lock.txt; pruebas locales; herramientas disponibles | pip check pasó, pero no hubo auditoría de CVE, SAST ni pentest. | Vulnerabilidades conocidas o errores de configuración podrían no detectarse en la revisión manual. | Ejecutar pip-audit/escáner equivalente, escaneo de secretos e inspección de configuración en CI. | Reporte fechado y remediación de severidades relevantes. |

### Resumen solicitado

**MINAT — AUDITORÍA PRECOMERCIAL**

- **Versión realmente evaluada:** 0.4.6 (proyecto y configuración); estado de trabajo local, con cambios de interfaz sin confirmar.
- **Fecha:** 2026-10-28.
- **Commit evaluado:** 6aa4398b5f3218aeb56295d4b95d02e02118d5d9.
- **Arquitectura identificada:** monolito modular FastAPI/Uvicorn; SQLite local y archivos; UI HTML/JavaScript; llamadas SOAP síncronas a SUNAT; tareas de fondo en el proceso.
- **Pruebas ejecutadas:** suite pytest sin BETA; Ruff lint y formato; pip check; benchmark local aislado 1/3/5/10 solicitudes; GET de salud y recursos estáticos; revisión estática.
- **Pruebas aprobadas:** pytest 837; Ruff lint; formato de 174 archivos; pip check; 57 operaciones del benchmark sin error; rutas GET consultadas respondieron 200.
- **Pruebas fallidas:** 0 en la suite ejecutada.
- **Cobertura de pruebas, si fue medida:** No medida.
- **Vulnerabilidades críticas:** 0 identificadas en revisión estática; no equivale a pentest o certificación.
- **Vulnerabilidades altas:** 1 hallazgo técnico de transporte LAN HTTP por defecto (MIN-01); los bloqueos altos de respaldo y evidencia SUNAT son riesgos operativos.
- **Riesgos tributarios:** no se verificó emisión real; cobertura limitada a factura, boleta y nota de crédito, con flujo de resumen diario; no incluye nota de débito/baja/venta al crédito.
- **Bloqueadores del piloto:** seguridad HTTP/LAN, respaldo y restauración reales sin demostrar, pruebas de BETA y procedimiento de contingencia no ejecutados.
- **Índice de preparación:** 55/100; valoración por rúbrica, no probabilidad.
- **Confianza en la evaluación:** Media; alta para código y comandos locales, baja para configuración instalada, interfaz visual y SUNAT real.
- **¿Apto para pruebas con SUNAT BETA?:** Sí, como siguiente etapa controlada con credenciales de prueba y autorización. Esta auditoría no hizo solicitudes BETA.
- **¿Apto para piloto supervisado en negocio real?:** No todavía; corregir transporte, continuidad y validar los flujos con el emisor real.
- **¿Apto para producción comercial general?:** No; falta evidencia real y un proceso de despliegue/soporte seguro.
- **¿Apto para operación SaaS multiempresa?:** No; no se probó PostgreSQL ni coordinación distribuida de los trabajos.
- **Próximas cinco acciones prioritarias:**
  1. Cerrar el perfil LAN seguro y activar modo producción correctamente.
  2. Exigir respaldo externo cifrado y ensayar restauración completa.
  3. Validar emisión, ticket/CDR, rechazo y reintento en BETA.
  4. Correlacionar estrictamente cada CDR con RUC/tipo/serie/número.
  5. Ensayar contingencias y flujo de caja con el cajero y el dueño del primer chifa.

## Fuentes oficiales y de referencia

- [SUNAT: resumen diario de boletas](https://orientacion.sunat.gob.pe/04-resumen-diario-boleta-de-venta-electronica).
- [SUNAT: preguntas frecuentes de comprobantes electrónicos](https://cpe.sunat.gob.pe/informacion_general/preguntas_frecuentes).
- [SUNAT: guías, manuales y servicios web](https://orientacion.sunat.gob.pe/guias-manuales-y-servicios-web).
- [SUNAT: proveedores de servicios electrónicos](https://cpe.sunat.gob.pe/aliados/pse).
- [OWASP ASVS](https://asvs.owasp.org/).
- [OWASP Top 10](https://owasp.org/projects/top-ten?lang=en).

## N. Respuesta de MINAT y estado de las correcciones

**Fecha:** 28 de octubre de 2026. Esta sección la agrega el equipo de MINAT después de la auditoría; el texto de arriba queda como lo entregó el auditor. **No es una reevaluación:** el índice y el dictamen los vuelve a dar quien audita. Lo que sí se puede decir con evidencia es qué se corrigió y qué sigue abierto.

| ID | Qué se hizo | Evidencia | Estado |
|---|---|---|---|
| MIN-01 | Sin pedirlo, MINAT atiende solo a `127.0.0.1`. La red del local se atiende **solo por HTTPS** (`MINAT_RED_LOCAL`, puerto 8443), con una autoridad propia de cada instalación que las tablets instalan una vez; las llaves privadas van cifradas con la llave maestra. Fuera de desarrollo, HTTP desde otro equipo recibe 403. La cookie lleva `Secure`, salvo en la ventana de la misma PC. La app de escritorio arranca en producción (sin `/docs`). `run.py` se niega a servir HTTP en `0.0.0.0` sin proxy | `tests/test_red_segura.py` (21). De punta a punta con el servidor real: HTTPS por la IP de la red valida contra la autoridad local, sin ella se rechaza, y por HTTP en esa IP nadie escucha | Corregido |
| MIN-02 | En producción no se gasta un número sin `MINAT_RESPALDO_RUTA`; reintentar e informar lo ya emitido sigue. `revisar_produccion` avisa si el respaldo está en el mismo disco. El arranque (escritorio y `run.py`) pone la base al día con copia previa, verificación y vuelta atrás si algo falla. En la PC del desarrollo la base pasó de `5e3a1c8f2b64` a `3e7a5c1d9b20` así | `tests/test_ambientes.py`, `tests/test_migracion_asistida.py` (7) | Corregido en el código. Falta restaurar en otra PC con el `.exe` |
| MIN-03 | Nada nuevo en esta ronda: no se hicieron pedidos a BETA ni a producción | | Pendiente: necesita la autorización y el certificado del negocio piloto |
| MIN-04 | La constancia se anota solo si nombra el mismo RUC, serie y número, y el mismo tipo cuando el nombre del XML lo trae. Una sin referencia o sin RUC ya no se da por buena | `tests/test_identidad_cdr.py` (15) | Corregido |
| MIN-05 | La foto de la base va cifrada (Fernet, llave derivada de la maestra por HKDF). El espejo de XML y CDR no, por decisión: son los comprobantes mismos y tienen que leerse sin MINAT; los `.pfx` van protegidos por su contraseña. Consecuencia documentada: sin la llave maestra, la foto no se abre | `tests/test_respaldo.py`, `tests/test_restauracion.py` | Corregido |
| MIN-06 | La oferta queda acotada a lo verificado: `docs/ALCANCE.md` dice qué se emite y qué no | `docs/ALCANCE.md` | Acotado. Nota de débito, baja y crédito siguen en el plan (P2) |
| MIN-07 | La misma comprobación en el primer envío y en el ticket del resumen, que además solo se consulta si es de un resumen de ese negocio | `tests/test_identidad_cdr.py`, `tests/test_ciclo_resumen.py` | Corregido |
| MIN-08 | Un candado del sistema operativo por tarea (reintento, respaldo, reportero): con varios procesos en el mismo equipo, cada tarea corre en uno solo, y si ese muere otro la toma | `tests/test_turno.py`, incluido un proceso que se mata | Corregido para un equipo. Varios servidores siguen sin soporte |
| MIN-09 | En producción la licencia se exige sin configurar nada; `false` la apaga a propósito y `revisar_produccion` lo marca | `tests/test_licencia.py` | Corregido |
| MIN-10 | Poppins y la paleta azul y gris son la identidad nueva que aprobó el dueño el 28 de octubre, no una inconsistencia | Capturas de la consola en escritorio y teléfono | Cerrado |
| MIN-11 | `pip-audit`: sin avisos en lo que corre en el servidor o en el `.exe`; `setuptools` actualizado y el `.exe` se sigue construyendo; quedan los de `pillow`, que es solo de desarrollo y se corrige con Python 3.11 o superior. `bandit`: 0 altos, 0 medios. Historial de git: sin secretos | `docs/SEGURIDAD.md`, "Dependencias y análisis" | Corregido. La prueba de penetración sigue sin hacerse |

### Lo que apareció al revisar este informe

| ID | Hallazgo | Qué se hizo | Estado |
|---|---|---|---|
| MIN-12 | La consola bajaba React de `unpkg.com` al abrir: sin internet en el local quedaba en blanco. El informe dice que no hay React; lo hay, dentro de `support.js` | React viaja con la consola (`app/web/consola/vendor/`), con los mismos bytes y la misma huella SRI | Corregido |
| MIN-13 | El plazo de tres días de la factura (sección E) no tenía alerta | Alerta `factura_por_vencer` (Crítica el último día) y control en `revisar_produccion` | Corregido |
| MIN-14 | En beta, las alertas de plazo decían "ya es una infracción" de comprobantes de prueba | En beta y simulado dicen que en producción lo sería y que estos no tienen efecto legal | Corregido |

### Lo que sigue abierto

1. Pruebas en BETA con el certificado y el RUC del negocio piloto (MIN-03), y después el primer comprobante real, con autorización expresa.
2. Restaurar en otra PC con el `.exe` y la llave maestra guardada.
3. Instalar la autoridad local en las tablets reales del local y recorrer la venta con la cajera (sección H).
4. El simulacro de contingencia con la cajera y el dueño: la guía ya está escrita (`docs/CONTINGENCIA.md`).
5. La consulta tributaria sobre la figura de PSE, si MINAT pasa a alojar certificados de terceros.
