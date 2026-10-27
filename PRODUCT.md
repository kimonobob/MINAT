# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- Personal de caja, que registra ventas y emite comprobantes.
- Personal de administración, que revisa los negocios y el estado de sus comprobantes.
- Ambos grupos tienen la misma prioridad visual en MINAT.

## Product Purpose

MINAT ayuda a negocios peruanos a emitir comprobantes electrónicos y gestionar su estado ante SUNAT.

## Operating Context

La Caja debe seguir permitiendo armar pedidos sin conexión. El envío de comprobantes a SUNAT requiere conexión. La administración opera en el mismo origen que la API.

## Capabilities and Constraints

La aplicación incluye Caja, Consola y Central. Conserva sus flujos actuales de emisión, consulta y administración. El POS puede estar en un entorno local con conectividad intermitente.

## Evidence on Hand

Las interfaces y rutas actuales viven bajo `app/web/`. No se deben inventar métricas, testimonios, precios ni resultados de clientes.

## Product Principles

- La operación de Caja debe seguir disponible sin conexión para armar pedidos.
- Los estados y las acciones deben ser fáciles de distinguir durante el trabajo diario.
- Caja y administración tienen igual importancia en el producto.
- La interfaz debe respetar los flujos existentes de emisión y administración.
