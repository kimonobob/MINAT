# Lo que MINAT hace hoy, y lo que no

Para vender sin prometer de más. Si algo no está en la primera tabla, MINAT no lo hace todavía, aunque el código esté preparado para agregarlo.

## Comprobantes y procesos

| Qué | Estado | Evidencia |
|---|---|---|
| Factura electrónica (01) | Sí | Aceptada en SUNAT beta (`docs/SUNAT_BETA_PRUEBAS.md`) |
| Boleta de venta electrónica (03) | Sí | Aceptada en SUNAT beta |
| Nota de crédito (07), que anula o corrige una factura o boleta aceptada | Sí | Aceptada en SUNAT beta |
| Resumen diario de boletas, con ticket y consulta | Sí | Aceptado en SUNAT beta |
| Reintento de lo que no llegó, con el mismo número | Sí | `tests/test_reintento_pendientes.py` |
| Consulta de la constancia (CDR) de lo que SUNAT ya tenía | Sí, solo en producción (beta no tiene el servicio) | `tests/test_reintento_pendientes.py`; falta probarla con un comprobante real |
| Venta al contado | Sí | |
| Operaciones gravadas, exoneradas, inafectas y de exportación | Sí, en el cálculo | `tests/` del motor tributario |
| Tasa de IGV por negocio (18 %, o la reducida de restaurantes MYPE) | Sí | |
| Facturas en dólares, con el tipo de cambio del día | Sí | |
| Representación impresa con QR | Sí | |

## Lo que no hace

| Qué | Qué pasa si un cliente lo necesita |
|---|---|
| Nota de débito (08) | No se puede emitir desde MINAT |
| Comunicación de baja | No: se anula con nota de crédito |
| Venta al crédito con cuotas | No: solo contado |
| Retenciones, percepciones y detracciones | No |
| Guía de remisión | No |
| Liquidación de compra, recibo por honorarios | No |
| Varias sucursales con inventario compartido | No: cada instalación es un local |
| Declarar o pagar impuestos | No, y no lo hace ningún sistema de facturación: lo hace el contador (Formulario 621) |

## Rubros

El único sistema de local terminado es el de **restaurante** (salón, cocina y caja). MINAT emite para cualquier negocio que use comprobantes de la primera tabla, pero una ferretería o una tienda necesitan su propio sistema de caja, o usar la caja genérica de MINAT (`/caja/`).

## Antes de prometer algo nuevo

Un tipo de comprobante nuevo no está listo hasta que tiene su prueba contra el esquema, su prueba de punta a punta y su aceptación en SUNAT beta, como los de la primera tabla.
