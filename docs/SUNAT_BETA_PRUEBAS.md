# Pruebas con SUNAT beta

Las pruebas locales (con SUNAT simulada) y las pruebas reales contra SUNAT beta van **separadas**. Una prueba local no demuestra que SUNAT acepte algo: solo que MINAT hace lo que se espera con la respuesta que se le simuló.

## Cómo se configura beta

| Variable | Valor | Para qué |
| --- | --- | --- |
| `SUNAT_ENV` | `beta` | `simulado`, `beta` o `produccion`. Cualquier otro valor no emite |
| `SUNAT_BETA_URL` | `https://e-beta.sunat.gob.pe/ol-ti-itcpfegem-beta/billService` | El WSDL es la misma dirección con `?wsdl`; si se pega así, MINAT lo quita |
| `SUNAT_BETA_USERNAME` / `SUNAT_BETA_PASSWORD` | `MODDATOS` / `MODDATOS` | Las credenciales **públicas** de beta del manual del programador. Nunca una Clave SOL real |
| `SUNAT_ALLOW_PRODUCTION` | `false` | Producción queda bloqueada aunque alguien escriba `SUNAT_ENV=produccion` |
| `SUNAT_ENABLE_LIVE_TESTS` | `false` | Las pruebas que hablan con beta no corren sin esto en `true` |

En beta el usuario es `[RUC]MODDATOS` y SUNAT acepta un certificado autofirmado (manual del programador, 2.3).

## Cómo correr las pruebas en vivo

```
SUNAT_ENABLE_LIVE_TESTS=true python -m scripts.pruebas_beta
```

El script crea un negocio de prueba (RUC ficticio 20123456789) en una **base temporal** y emite por la API de MINAT, igual que la caja. No toca la base ni el `.env` de la máquina. Todo queda en `data/archivo/beta-AAAAMMDD-HHMMSS/`, que está fuera de git: la base, los XML firmados, las constancias y `evidencia.json`.

Las series arrancan en un número derivado de la hora, porque beta recuerda lo que ya recibió con este RUC. Los envíos van uno tras otro, sin carga: beta es un servicio compartido.

## Evidencia del 27 de octubre de 2026

Ambiente: SUNAT beta, `https://e-beta.sunat.gob.pe/ol-ti-itcpfegem-beta/billService`. RUC emisor ficticio 20123456789, certificado autofirmado.

### Primera corrida (01:07)

| Caso | Esperado | Obtenido | Código | Tiempo |
| --- | --- | --- | --- | --- |
| A, boleta B001-83081248 por S/ 5.00 | Aceptada | Aceptada: "La Boleta numero B001-83081248, ha sido aceptada" | 0 | 319 ms |
| B, factura F001-83081248 por S/ 118.00 (100.00 + 18.00) | Aceptada | Aceptada | 0 | 197 ms |
| C, nota de crédito F001-83081248 que anula la factura B | Aceptada | Aceptada | 0 | 173 ms |
| D, resumen diario | Ticket | **Rechazado**: "El XML no contiene el tag de la tasa del tributo de la línea... Tasa del tributo faltante para código 1000" | **2992** | 175 ms |

El caso D destapó un bug real: el resumen no llevaba `cbc:Percent` en cada línea. Ninguna prueba local lo habría encontrado, porque ninguna regla local pedía ese dato. Se corrigió en `ec19fed`.

### Segunda corrida, con el arreglo (01:09)

| Caso | Esperado | Obtenido | Código | Tiempo |
| --- | --- | --- | --- | --- |
| A, boleta B001-83081360 por S/ 5.00 | Aceptada | Aceptada | 0 | 346 ms |
| B, factura F001-83081360 por S/ 118.00 | Aceptada | Aceptada | 0 | 227 ms |
| C, nota de crédito F001-83081360 | Aceptada | Aceptada | 0 | 214 ms |
| D, envío del resumen (3 boletas) | Ticket | Ticket 1793081468813 | n/a | 228 ms |
| D, consulta del ticket (getStatus) | Aceptado | "El Resumen diario RC-20261027-1, ha sido aceptado" | 0 | 3219 ms (incluye la espera) |

Las tres boletas del resumen ya se habían enviado una por una con `sendBill` y estaban aceptadas, y beta igual aceptó el resumen que las incluye. **En producción no está verificado.**

Archivos producidos: `data/archivo/beta-20261027-010725/` y `data/archivo/beta-20261027-010918/` (en cada una: `beta.db`, `storage/xml/`, `storage/cdr/` y `evidencia.json`). No contienen secretos: el certificado es autofirmado de prueba y las credenciales son las públicas.

## Evidencia del 28 de octubre de 2026

Con el código que agregó la comprobación estricta de la constancia (RUC, serie, número y tipo; en el resumen, su identificador), la red por HTTPS y el respaldo cifrado. Mismo ambiente, mismo RUC ficticio, certificado autofirmado y credenciales públicas. Corrida de las 08:37, con `SUNAT_ENABLE_LIVE_TESTS=true python -m scripts.pruebas_beta`.

| Caso | Esperado | Obtenido | Código | Tiempo |
| --- | --- | --- | --- | --- |
| A, boleta B001-83194682 por S/ 5.00 | Aceptada | "La Boleta numero B001-83194682, ha sido aceptada" | 0 | 396 ms |
| B, factura F001-83194682 por S/ 118.00 | Aceptada | "La Factura numero F001-83194682, ha sido aceptada" | 0 | 189 ms |
| C, nota de crédito F001-83194682 que anula la factura B | Aceptada | "La Nota de Credito numero F001-83194682, ha sido aceptada" | 0 | 181 ms |
| D, resumen diario (envío) | Ticket | Ticket 1793194791122, 3 boletas informadas | | 240 ms |
| D, resumen diario (consulta) | Aceptado | "El Resumen diario RC-20261028-1, ha sido aceptado" | 0 | 3177 ms |

Las cuatro constancias de verdad pasaron la comprobación nueva: nombran el RUC, la serie, el número y el tipo del documento que se envió. Archivos: `data/archivo/beta-20261028-083759/` (fuera de git; sin secretos).

## Fallos controlados (caso E), probados localmente

Se prueban con respuestas simuladas, no contra beta: provocarlos en un servicio compartido sería abusar de él.

| Fallo | Lo que hace MINAT | Prueba |
| --- | --- | --- |
| Timeout o sin internet | Queda pendiente y se reintenta con el mismo número | `test_reintento_pendientes.py::test_si_sunat_sigue_caida_queda_pendiente` |
| Credenciales incorrectas (0102) | Pendiente, no rechazado | `test_emision_robusta.py::test_lo_que_no_es_culpa_del_comprobante_lo_deja_pendiente` |
| Excepción de SUNAT (0109, 0130) | Pendiente con el código anotado | ídem |
| Constancia ilegible | Pendiente, 502 en vez de 500 | `test_emision_robusta.py::test_una_respuesta_ilegible_deja_el_comprobante_pendiente` |
| Respuesta SOAP que no es XML | Error de envío, pendiente | `test_envio_sunat.py::test_una_respuesta_ilegible_avisa` |
| Respuesta incompleta (sin `applicationResponse`) | Error de envío, pendiente | `test_envio_sunat.py::test_una_respuesta_sin_applicationresponse_avisa` |
| Página de error HTTP en vez de SOAP | No se confunde con una respuesta | `test_envio_sunat.py::test_una_pagina_de_error_no_se_confunde_con_una_respuesta` |
| Constancia de rechazo (2335) | Rechazado y la venta queda libre para corregirse | `test_emision_robusta.py::test_una_venta_rechazada_en_la_constancia_se_puede_volver_a_cobrar` |
| Ticket del resumen todavía en proceso | Se vuelve a consultar | `test_resumen.py::test_get_status_en_proceso_no_trae_cdr` |
| Disco sin espacio al guardar el XML | No se envía ni se registra nada | `test_emision_robusta.py::test_si_no_se_puede_guardar_el_xml_no_se_envia_nada` |
| Caída del programa durante el envío | La fila ya existe como pendiente | `test_emision_robusta.py::test_si_el_programa_cae_durante_el_envio_el_comprobante_queda_pendiente` |
| Reintento después de reiniciar | La ronda automática lo toma de la base | `test_reintento_pendientes.py::test_la_ronda_automatica_los_resuelve` |
| Dos cajas emitiendo a la vez | Números distintos, sin huecos | `test_negocios.py` (8 hilos, 20 reservas) y `test_emision_simultanea.py` |
| Doble petición de la misma venta | Un solo comprobante | `test_referencia_externa.py` |
| Reenvío de algo que SUNAT ya tenía (1033) | No se reenvía más; espera la constancia | `test_reintento_pendientes.py::test_ya_registrado_no_se_vuelve_a_mandar` |

Resultado local al cierre: **784 aprobadas, 1 omitida, 3 de beta excluidas**, 0 fallidas.

## Lo que no se pudo probar

- **Consulta de CDR (`getStatusCdr`)**: el servicio existe solo en producción. Queda **BLOQUEADO** hasta tener credenciales reales.
- **Producción**: ningún comprobante real se ha emitido. Queda **BLOQUEADO** hasta tener RUC, certificado y Clave SOL de un negocio habilitado.
