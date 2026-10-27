# Hoja de ruta de MINAT 1.0

Estado al 27 de octubre de 2026, rama `minat-1.0`. **IMPLEMENTADO** quiere decir código con prueba que pasa; **PROBADO EN SUNAT BETA**, además aceptado por el servicio real de pruebas.

## Fase 0: protección del proyecto

| Tarea | Estado | Evidencia |
| --- | --- | --- |
| Respaldo de la base local antes de tocar nada | IMPLEMENTADO | `data/archivo/minat-2026-10-27-antes-de-minat-1.0.db` (`integrity_check: ok`) |
| Recuperar en git el código no versionado (0.4.6, reintento, rediseño) | IMPLEMENTADO | `7025b1e` en la rama `minat-1.0` |
| Revisión de secretos en archivos y en todo el historial de git | IMPLEMENTADO | Ningún secreto en git. Ver `AUDITORIA_MINAT.md` |
| Auditoría de dependencias con pip-audit | IMPLEMENTADO | `certifi` actualizado; `pillow` y `pypdf` anotados |
| Suite existente como línea base | IMPLEMENTADO | 725 aprobadas, 0 fallidas |

## Fase 1: correcciones críticas

| Tarea | Estado | Commit |
| --- | --- | --- |
| Aislamiento: central solo para MINAT; contador sin escritura | IMPLEMENTADO | `12c32f1` |
| Excepciones de SUNAT no son rechazos | IMPLEMENTADO | `ea98757` |
| Registro antes de enviar; caída y respuesta ilegible quedan pendientes | IMPLEMENTADO | `ea98757` |
| Historial de estados y migración faltante | IMPLEMENTADO | `0398bbf` |
| Lector XML seguro (XXE) | IMPLEMENTADO | `a4e13b8` |
| Versiones exactas de dependencias | IMPLEMENTADO | `cc1f387` |
| Prueba de la fecha fija | IMPLEMENTADO | ya corregida antes de la auditoría |

## Fase 2: SUNAT beta

| Tarea | Estado | Commit / evidencia |
| --- | --- | --- |
| Ambientes `simulado`, `beta`, `produccion`; producción con doble candado | IMPLEMENTADO | `0a75277` |
| Direcciones y usuario de beta configurables | IMPLEMENTADO | `0a75277` |
| Boleta, factura y nota de crédito | PROBADO EN SUNAT BETA | `SUNAT_BETA_PRUEBAS.md`, código 0 |
| Resumen diario con ticket y getStatus | PROBADO EN SUNAT BETA | Falló con 2992, corregido en `ec19fed`, aceptado |
| Fallos controlados (caso E) | IMPLEMENTADO | 15 casos, ver `SUNAT_BETA_PRUEBAS.md` |
| Consulta de CDR en producción | BLOQUEADO | Necesita credenciales de producción |

## Fase 3: estabilidad comercial

| Tarea | Estado | Commit |
| --- | --- | --- |
| Verificación de integridad de XML y CDR | IMPLEMENTADO | `9835a3c` |
| Pruebas aisladas de los datos reales y del respaldo | IMPLEMENTADO | `9835a3c`, `62812d1` |
| Producción exige llave maestra | IMPLEMENTADO | `62812d1` |
| Llave de firma movible y cifrable | IMPLEMENTADO | `015f2fc` |
| Mover y cifrar la llave de firma real | BLOQUEADO | Decisión tuya; pasos en `SEGURIDAD.md` |
| Foto de la base cada hora, con poda, y espejo completo (XML, CDR, certificados) | IMPLEMENTADO | `app/core/respaldo.py` |
| Restauración que adelanta las series y revisa secretos y certificados | IMPLEMENTADO | `scripts/restaurar.py` |
| Ensayo de restauración desde respaldo | PROBADO LOCALMENTE | Fiel, sin pérdidas, sobre los datos reales (`RELEASE_CHECKLIST.md`) |
| Alerta de certificado que no abre | IMPLEMENTADO | Encontró dos certificados pisados por las pruebas |
| Recuperar los certificados de 20123456789 y 20131312955 | BLOQUEADO | Historial de OneDrive o volver a cargarlos |
| Restaurar desde el `.exe` sin Python (hoy se restaura con el script o a mano) | PENDIENTE | |
| Respaldo cifrado | PENDIENTE | |
| Alerta de vencimiento de licencia y período de gracia | PENDIENTE | |
| Migrar a Python 3.12 y reconstruir el `.exe` | PENDIENTE | Python 3.10 termina su soporte en octubre de 2026 |

## Fase 4: experiencia empresarial

| Tarea | Estado |
| --- | --- |
| Módulos por rubro sobre el catálogo de interfaces existente | PENDIENTE (diseño en `ARQUITECTURA_MINAT_1_0.md`) |
| Inventario básico para restaurante | PENDIENTE |
| Caja en React + TypeScript, migrada pantalla por pantalla | PENDIENTE |
| Nota de débito y comunicación de baja | PENDIENTE |
| Estado REQUIERE_REVISION para lo que el reintento no resuelve | PENDIENTE |

## Fase 5: MINAT Central

| Tarea | Estado |
| --- | --- |
| Suite completa contra PostgreSQL | PENDIENTE |
| Planes con límites que el backend aplique | PENDIENTE |
| Sincronización idempotente basada en `comprobante_eventos` | PENDIENTE |
| Cola de envíos para un servidor con muchos negocios | PENDIENTE |
| Restringir la fuente de actualizaciones (SSRF) | PENDIENTE |

## Fase 6: piloto

Ver `RELEASE_CHECKLIST.md`. Bloqueado hasta tener un negocio real habilitado y responder la lista normativa de `PLAN_COMERCIALIZACION.md`.

## Siguiente prioridad

1. Recuperar los certificados de 20123456789 y 20131312955: hoy esos negocios no pueden firmar.
2. Mover y cifrar la llave de firma (es lo que protege las actualizaciones de todos los locales).
3. Responder si MINAT actúa como PSE: define si el modelo de negocio necesita un registro propio.
4. Reunir RUC, certificado y Clave SOL del chifa para el piloto.
