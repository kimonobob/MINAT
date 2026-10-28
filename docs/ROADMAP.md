# Hoja de ruta de MINAT 1.0

Estado al 28 de octubre de 2026, rama `minat-1.0`, revisado ese día contra el código y no contra los documentos. **IMPLEMENTADO** quiere decir código con prueba que pasa; **PROBADO LOCALMENTE**, además ejecutado de verdad en esta PC (el servidor, el `.exe`, una restauración); **PROBADO EN SUNAT BETA**, aceptado por el servicio real de pruebas.

Suite completa el 28/10, en Python 3.13: 1053 aprobadas, 1 omitida, 0 fallidas; cobertura de `app/`, 93 %; ningún aviso en las dependencias (`docs/analisis/analisis-2026-10-28.md`). Versión 0.9.0, la del piloto.

## Fase 0: protección del proyecto

| Tarea | Estado | Evidencia |
| --- | --- | --- |
| Respaldo de la base local antes de tocar nada | IMPLEMENTADO | `data/archivo/minat-2026-10-27-antes-de-minat-1.0.db` (`integrity_check: ok`) |
| Recuperar en git el código no versionado (0.4.6, reintento, rediseño) | IMPLEMENTADO | `7025b1e` en la rama `minat-1.0` |
| Revisión de secretos en archivos y en todo el historial de git | IMPLEMENTADO | Ningún secreto en git; `_claves_render.json` está en `.gitignore` y nunca entró al historial |
| Auditoría de dependencias | IMPLEMENTADO | `python -m scripts.auditar`: ningún aviso en los 81 paquetes (Python 3.13) |
| Suite existente como línea base | IMPLEMENTADO | 725 aprobadas al empezar |
| El POS del local (`MINAT_POS_RUTA`) al día en su git | IMPLEMENTADO | `3ec8520` en su repositorio, que desde el 28/10 es privado |

## Fase 1: correcciones críticas

| Tarea | Estado | Commit |
| --- | --- | --- |
| Aislamiento: central solo para MINAT; contador sin escritura | IMPLEMENTADO | `12c32f1` |
| Excepciones de SUNAT no son rechazos | IMPLEMENTADO | `ea98757` |
| Registro antes de enviar; caída y respuesta ilegible quedan pendientes | IMPLEMENTADO | `ea98757` |
| Historial de estados y migración faltante | IMPLEMENTADO | `0398bbf` |
| Lector XML seguro (XXE) | IMPLEMENTADO | `a4e13b8` |
| Versiones exactas de dependencias | IMPLEMENTADO | `cc1f387` |
| Prueba de la fecha fija | IMPLEMENTADO | La suite del 28/10 pasa entera |
| La constancia solo se anota si es del comprobante (RUC, serie, número y tipo) | IMPLEMENTADO | `00971bc` |
| Alerta y control del plazo de 3 días de las facturas | IMPLEMENTADO | `00971bc` |

## Fase 2: SUNAT beta

| Tarea | Estado | Commit / evidencia |
| --- | --- | --- |
| Ambientes `simulado`, `beta`, `produccion`; producción con doble candado | IMPLEMENTADO | `0a75277` |
| Direcciones y usuario de beta configurables | IMPLEMENTADO | `0a75277` |
| Boleta, factura y nota de crédito | PROBADO EN SUNAT BETA | 27/10 y otra vez el 28/10 con el código actual, código 0 (`SUNAT_BETA_PRUEBAS.md`) |
| Resumen diario con ticket y getStatus | PROBADO EN SUNAT BETA | Falló con 2992, corregido en `ec19fed`; aceptado el 27 y el 28/10 |
| Fallos controlados (caso E) | IMPLEMENTADO | 15 casos con su prueba; el 28/10 se comprobó que cada prueba citada existe |
| Un rechazo y una observación de beta, no armados | PENDIENTE | Hoy solo contra constancias armadas en la suite; se hace con el emisor real, en la instalación de pruebas (`PILOTO.md`, punto 3) |
| Consulta de CDR en producción | BLOQUEADO | Implementada (`getStatusCdr`); el servicio solo existe en producción |

## Fase 3: estabilidad comercial

| Tarea | Estado | Commit / evidencia |
| --- | --- | --- |
| Verificación de integridad de XML y CDR | IMPLEMENTADO | `9835a3c` |
| Pruebas aisladas de los datos reales y del respaldo | IMPLEMENTADO | `9835a3c`, `62812d1` |
| Producción exige llave maestra | IMPLEMENTADO | `62812d1` |
| Llave de firma movible y cifrable | IMPLEMENTADO | `015f2fc` |
| Mover y cifrar la llave de firma real | BLOQUEADO | Decisión tuya; pasos en `SEGURIDAD.md` |
| Foto de la base cada hora, con poda, y espejo completo (XML, CDR, certificados) | IMPLEMENTADO | `app/core/respaldo.py` |
| Respaldo cifrado | IMPLEMENTADO | `00971bc`: la foto va cifrada con la llave maestra |
| Carpeta del respaldo cerrada a otros usuarios | PROBADO LOCALMENTE | `24d106b`; aplicado en esta PC el 28/10 |
| Restauración que adelanta las series y revisa secretos y certificados | IMPLEMENTADO | `scripts/restaurar.py` |
| Ensayo de restauración desde respaldo | PROBADO LOCALMENTE | Fiel el 27 y el 28/10, con la foto cifrada (`RELEASE_CHECKLIST.md`) |
| Restaurar en otra PC con el `.exe`, sin Python | IMPLEMENTADO | `MINAT.exe --restaurar`, probado con el `.exe` de Python 3.13 sobre el respaldo real el 28/10; falta hacerlo en otra PC |
| Red del local solo por HTTPS, con autoridad propia | PROBADO LOCALMENTE | `00971bc`; de punta a punta el 28/10. En las tablets del local: PENDIENTE |
| En producción no arranca sin llave, respaldo cerrado ni base al día | IMPLEMENTADO | `24d106b` |
| El `.exe` lleva Alembic y migra desde cada versión publicada | PROBADO LOCALMENTE | `.exe` construido el 28/10: de la 0008 a la 0011 con sus datos |
| Una sola copia de cada tarea de fondo por equipo | IMPLEMENTADO | `00971bc` |
| Una instalación emite en un solo ambiente (pruebas o producción) | IMPLEMENTADO | `tests/test_ambiente.py`: la que emitió pruebas no arranca ni emite en producción |
| Plan de reversión y guía del piloto | IMPLEMENTADO | `docs/PILOTO.md`; al actualizarse, MINAT deja `MINAT-anterior.exe` |
| Carga con varias cajas | PROBADO LOCALMENTE | 20 a la vez y 5 sin pausa, sin errores ni números repetidos (`docs/analisis/carga-2026-10-28.md`) |
| Análisis automático en cada subida | IMPLEMENTADO | `.github/workflows/calidad.yml`; todavía no corrió en GitHub |
| Alerta de certificado que no abre | IMPLEMENTADO | Encontró dos certificados pisados por las pruebas |
| Recuperar los certificados de 20123456789 y 20131312955 | BLOQUEADO | Historial de OneDrive o volver a cargarlos; `revisar_produccion` los marca GRAVE |
| Licencia con 5 días de gracia y su estado en la ficha del negocio | IMPLEMENTADO | `app/core/licencia.py` |
| Aviso en Alertas antes de que venza la licencia | IMPLEMENTADO | 7 días antes, en la gracia y vencida (`tests/test_licencia.py`) |
| Migrar a Python 3.13 y reconstruir el `.exe` | PROBADO LOCALMENTE | Suite completa, y `.exe` construido y probado en esta PC el 28/10 (migra de la 0011 a la 0013 con sus datos, restaura el respaldo real, cierra el respaldo). Encontró que faltaba `alembic` en los requisitos. Falta en la PC del local |

## Fase 4: experiencia empresarial

| Tarea | Estado | Evidencia |
| --- | --- | --- |
| Interfaz de restaurante: caja, cocina, mozo y administración | IMPLEMENTADO en el POS | MINAT la sirve en `/local` desde `MINAT_POS_RUTA`; sus pruebas no están en este repositorio |
| Interfaces para bodega, tienda y servicios | PENDIENTE | Los rubros están en el catálogo, sin interfaz |
| Inventario, cotizaciones, código de barras, delivery | PENDIENTE | No hay código |
| Sincronización entre equipos del POS por MINAT, con equipos enlazados | PROBADO LOCALMENTE | `app/negocios/salon.py`, `tests/test_salon.py`; dos navegadores sincronizando por un MINAT aislado, 28/10 |
| Consola con la marca nueva | IMPLEMENTADO | `abd258a` |
| Caja y central con la marca nueva | PENDIENTE | `DESIGN.md` |
| Modo oscuro | PENDIENTE | Ninguna pantalla lo tiene |
| Caja en React + TypeScript, migrada pantalla por pantalla | PENDIENTE | |
| Nota de débito y comunicación de baja | PENDIENTE | Solo existen 01, 03 y 07 |
| Estado REQUIERE_REVISION para lo que el reintento no resuelve | IMPLEMENTADO | Clave SOL rechazada o archivo ilegible: no se reintenta solo y la alerta dice qué corregir (`tests/test_reintento_pendientes.py`) |
| Quitar la consola vieja (`app/web/consola/index.anterior.html`) | IMPLEMENTADO | Ya no se sirve (404) |
| La ficha de cada comprobante con sus datos de verdad | IMPLEMENTADO | Antes mostraba líneas, hash y motivos de rechazo de ejemplo |
| Textos blancos sobre fondo claro en la consola (llave nueva, credenciales, códigos de activación y licencia) | IMPLEMENTADO | Venían del cambio de marca |

## Fase 5: MINAT Central

| Tarea | Estado |
| --- | --- |
| Reporte de cada local al central | IMPLEMENTADO (`app/central/`) |
| Suite completa contra PostgreSQL | PENDIENTE |
| Planes con límites que el backend aplique | PENDIENTE (propuesta en `PLAN_COMERCIALIZACION.md`) |
| Sincronización idempotente basada en `comprobante_eventos` | PENDIENTE |
| Cola de envíos para un servidor con muchos negocios | PENDIENTE |
| Restringir la fuente de actualizaciones (SSRF) | IMPLEMENTADO (`24d106b`) |

## Fase 6: piloto

`RELEASE_CHECKLIST.md`: 23 puntos cumplidos y 17 abiertos al 28/10. Bloqueado hasta tener un negocio real habilitado y responder la lista normativa de `PLAN_COMERCIALIZACION.md`.

## Siguiente prioridad

Lo que queda para el piloto es del dueño de MINAT y del negocio, en el orden de [`PILOTO.md`](PILOTO.md):

1. Pausar o borrar el proyecto del servicio de sincronización que usaba el POS y cambiar su clave, que estuvo publicada.
2. Guardar la llave maestra fuera de la PC y mover y cifrar la llave de firma.
3. Del negocio: RUC inscrito como emisor por sistema propio, certificado de producción y usuario secundario de Clave SOL. La respuesta sobre PSE y los términos del piloto.
4. Instalar el `.exe` 0.9.0 en la PC del local como instalación limpia de producción (sin emitir hasta habilitar), con la autoridad y el enlace en cada tablet.
5. Pruebas con el emisor real y el simulacro con la cajera, en una instalación aparte.
6. La autorización para habilitar producción.
