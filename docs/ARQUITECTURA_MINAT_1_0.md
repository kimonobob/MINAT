# Arquitectura de MINAT 1.0

Cómo crece MINAT desde la 0.4.6 sin reescribirse. Lo marcado **IMPLEMENTADO** existe en la rama `minat-1.0` con pruebas; el resto es diseño (**PENDIENTE**).

## Principio

Se conserva lo que funciona: Python, FastAPI, SQLAlchemy, el motor tributario con `Decimal`, la firma XAdES-BES y el cliente SOAP propio. No se migra a otro framework por modernidad. Cada cambio se hace en pasos pequeños, con prueba y reversibles.

## Capas, como están hoy

| Capa | Dónde | Qué hace |
| --- | --- | --- |
| Dominio tributario | `app/tributacion/domain/`, `services/` | Comprobante, ítems, totales, validaciones. `Decimal`, sin red ni base |
| SUNAT | `app/tributacion/sunat/` | XML UBL 2.1, firma, ZIP, cliente SOAP, CDR, simulador, lector XML seguro |
| Orquestación | `app/tributacion/emision.py`, `reintento.py`, `integridad.py`, `ambiente.py` | El camino de una venta, los pendientes, la verificación del disco, y que una instalación no mezcle pruebas con producción |
| Negocios y registro | `app/negocios/` | Negocios, series, comprobantes, historial, alertas, contabilidad, el salón del local (`salon.py`: equipos enlazados, estado compartido y presencia) |
| Núcleo | `app/core/` | Configuración, base, usuarios, secretos, licencias, firma, actualizaciones |
| API | `app/api/routes/` | Caja (`tributacion`, `panel`), consola (`maestro`), `central`, `sesion`, y el salón para el POS (`salon`, con la llave de cada equipo) |
| Pantallas | `app/web/` | Caja, consola, central, marca |

Una regla de esta auditoría: todo lo que habla con SUNAT pasa por `cliente_soap.cliente_para()`, y todo lo que lee XML de afuera por `xml_seguro.leer()`. Un solo sitio para cada cosa que cuesta caro hacer dos veces distinto.

## Estados tributarios

Hoy un comprobante tiene cuatro estados. El prompt propone doce. No se agregan todos: varios son pasos internos que duran milisegundos dentro de una misma función, y guardarlos como estado solo agrega transiciones que nadie consulta.

| Estado propuesto | En MINAT | Por qué |
| --- | --- | --- |
| CREADO, XML_GENERADO, FIRMADO | No se guardan | Ocurren dentro de `firmar_enviar_y_registrar` antes del primer guardado; si algo falla ahí no se envía nada (probado: disco lleno) |
| PENDIENTE_ENVIO, ENVIADO, PENDIENTE_RESPUESTA, ERROR_TRANSITORIO | `pendiente` + `codigo_sunat` | El registro se escribe como pendiente antes de enviar (IMPLEMENTADO). El código distingue "sin respuesta" de "SUNAT dijo 0109" |
| ACEPTADO, ACEPTADO_CON_OBSERVACIONES, RECHAZADO | Iguales | Ya existían |
| REQUIERE_REVISION | `pendiente` con un código que reenviar no arregla (IMPLEMENTADO 28/10) | Clave SOL rechazada (0101 a 0106, 0111 a 0113, 0154) o archivo que SUNAT no puede leer (0151 a 0161, 0300 a 0306). Sigue sin informar, así que los plazos y el resumen lo tratan como pendiente; lo único distinto es que el reintento automático no lo toca y la alerta dice qué corregir (`cdr.requiere_revision`) |
| ANULADO | PENDIENTE | Con nota de crédito ya se anula una venta; el estado ANULADO llega con la comunicación de baja |

El **historial** de cada cambio sí está (IMPLEMENTADO): tabla `comprobante_eventos`, escrita por un hook de SQLAlchemy en cada cambio de estado o de código SUNAT, venga de donde venga.

## Ambientes SUNAT (IMPLEMENTADO)

| `SUNAT_ENV` | Sale a la red | Requisitos |
| --- | --- | --- |
| `simulado` | No | Ninguno. Constancias marcadas como simuladas, tickets `SIM-` |
| `beta` | Sí, a beta | Ninguno extra. Usuario público `MODDATOS` |
| `produccion` | Sí, a producción | `SUNAT_ALLOW_PRODUCTION=true` + `MINAT_LLAVE_MAESTRA` + Clave SOL del negocio |

Cualquier otro valor no emite. Las direcciones son configurables.

Una instalación emite en uno solo: la primera emisión anota si es de pruebas o de producción, y desde ahí MINAT no arranca ni emite en el otro (`app/tributacion/ambiente.py`). Los comprobantes no guardan a qué SUNAT fueron, y sin esto el resumen diario de producción podría informar boletas de prueba.

## MINAT Local y MINAT Central

```
  PC del local                                   Servidor de MINAT
  ┌──────────────────────────────┐              ┌────────────────────────────┐
  │ Caja / cocina / mozo (POS)   │              │ MINAT Central              │
  │        │                     │   parte      │  instalaciones, versiones  │
  │ MINAT Local (FastAPI+SQLite) │ ───────────▶ │  licencias y planes        │
  │  emisión, pendientes,        │  (saliente,  │  alertas técnicas, soporte │
  │  reintento, respaldo         │   cada 10')  │  PostgreSQL                │
  └──────────────────────────────┘              └────────────────────────────┘
             │ SOAP
             ▼
           SUNAT
```

**Local** emite: la venta no depende de internet para registrarse, y lo que no llegó a SUNAT queda pendiente y se reintenta. **Central** mira y administra; no emite (es una decisión de diseño que ya está en `central.py`: emitir desde el central sería otra figura ante SUNAT).

### Sincronización (PENDIENTE)

Hoy el local manda un "parte" con su estado cada 10 minutos (IMPLEMENTADO). Para MINAT 1.0:

1. **Saliente siempre**: el local inicia la conexión; el central nunca entra al local.
2. **Idempotente**: cada envío lleva el `id` del último evento de `comprobante_eventos` que el central ya confirmó. Reenviar lo mismo no duplica.
3. **Versionado**: el parte lleva la versión de su formato; el central acepta la actual y la anterior.
4. **Conflictos**: el local es dueño de sus comprobantes (el central nunca los cambia); el central es dueño de licencias y planes (el local nunca los cambia). Así no hay escrituras cruzadas que resolver.
5. **Recuperación**: si el central estuvo caído, el local manda lo pendiente en lotes al volver.

### Base de datos

- **Local: SQLite** con WAL. La concurrencia está probada (8 hilos, sin números repetidos). Alcanza para un local con varias cajas: medida el 28/10/2026 con uvicorn por TCP y SUNAT simulada, 20 cajas emitiendo a la vez y 5 sin pausa durante un minuto (1335 boletas, en Python 3.13) no dieron errores ni repitieron o saltaron números, y la memoria no creció (`docs/analisis/carga-2026-10-28.md`). Con SUNAT real cada boleta suma lo que tarde SUNAT en contestar.
- **Central: PostgreSQL** (`psycopg` ya está en `requirements.txt`). PENDIENTE: correr la suite contra PostgreSQL en CI antes de usarlo.

### Tareas de fondo con varios procesos

El reintento, el respaldo y el reportero viven dentro del servicio. Con varios procesos en el mismo equipo (`--workers`), cada tarea corre en uno solo: un candado del sistema operativo por tarea (`app/core/turno.py`), que se suelta solo si el proceso muere. **Varios servidores no están soportados**: dos equipos con la misma base harían dos rondas. Para eso hace falta un candado en la base o una cola, y hasta entonces MINAT corre en un solo servidor.

### La red del local

Sin pedirlo, MINAT atiende solo a `127.0.0.1`. Con `MINAT_RED_LOCAL`, abre una segunda puerta solo por HTTPS para las tablets (`app/core/servidor.py`), con una autoridad propia de cada instalación (`app/core/tls_local.py`). Fuera de desarrollo, HTTP desde otro equipo se rechaza en `app/main.py`. Detalle en `docs/SEGURIDAD.md`.

### Envío fuera de la petición (PENDIENTE)

Hoy la caja espera a SUNAT (hasta `SUNAT_ESPERA`, 20 s) dentro de su petición. En el local es aceptable. Si un servidor atendiera a muchos negocios, el envío pasa a una cola, y como el registro ya se escribe como pendiente antes de enviar, la cola puede tomar los pendientes sin cambiar el modelo.

## Interfaz adaptable al rubro

La base ya existe y es la correcta: cada negocio tiene un **segmento** (`restaurante`, `bodega`, `tienda`, `servicios`) y una **interfaz** enlazada de un catálogo de código (`app/negocios/interfaces.py`), con sus pantallas. Hoy hay una interfaz: `restaurante` (caja, cocina, mozo, admin).

Diseño para MINAT 1.0 (PENDIENTE):

1. **Núcleo compartido**: emisión, comprobantes, clientes, caja, reportes, usuarios. Igual para todos.
2. **Módulos**: cada interfaz del catálogo declara los módulos que trae (`mesas`, `cocina`, `delivery`, `inventario`, `cotizaciones`, `codigo_de_barras`, `agenda`...). Un módulo es un conjunto de pantallas y rutas, no una copia del sistema.
3. **Activación**: un módulo se ve si (a) la interfaz del negocio lo trae, (b) el plan de su licencia lo incluye y (c) la cuenta tiene permiso. Las tres se deciden en el backend; la pantalla solo pinta lo que el backend devuelve.
4. **Primer módulo nuevo**: inventario básico para restaurante (insumos por plato), porque el negocio ya existe y da un piloto real.

| Rubro | Interfaz | Módulos propios sobre el núcleo |
| --- | --- | --- |
| Restaurante y chifa | `restaurante` (existe) | mesas, comandas, cocina, delivery, complementos |
| Ferretería | `ferreteria` | unidades de medida, precios por volumen, cotizaciones, proveedores |
| Tienda | `tienda` | código de barras, promociones, venta rápida |
| Servicios | `servicios` | cotizaciones, órdenes de servicio, agenda, cobros |

## Pantallas modernas (PENDIENTE)

Las pantallas actuales funcionan y no se reemplazan de golpe. Plan:

- Las nuevas pantallas se escriben con **React + TypeScript + Vite + Tailwind**, servidas por FastAPI como estáticos (sin servidor de Node en el local).
- Se migra una pantalla a la vez, empezando por la que más se usa (la caja), con la vieja disponible hasta que la nueva pase su prueba.
- **Next.js no** para el local: agrega un servidor que el local no necesita. Para el portal del central se evaluará si su ventaja es real.
- El diseño parte de `DESIGN.md` y `PRODUCT.md` (ya en el repo).

## Lo que no se hará

- Reescribir el motor tributario o la firma sin pruebas de regresión contra el XSD y contra beta.
- Una base por sector o un sistema por rubro: un núcleo con módulos.
- Producción automática: la habilita una persona, con los tres requisitos.
