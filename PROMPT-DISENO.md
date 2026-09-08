# Prompt para diseñar las pantallas que faltan

Pégalo en Claude Design. Está escrito para que el diseñador tenga los datos
reales del sistema, no un enunciado genérico: la mayoría de los errores de
diseño en paneles como este salen de no saber qué estados existen de verdad.

---

## El prompt

Diseña las pantallas que faltan de **MINAT**, un motor de facturación
electrónica para SUNAT (Perú) que atiende a varios negocios pequeños —
chifas, pollerías, bodegas— desde un solo sistema.

Aplica el sistema de marca **Quipu** que ya existe. No lo reinventes: úsalo.

### El sistema de marca (ya definido, respétalo)

**Cinco colores, un rol cada uno. No entra un sexto.**

| Nombre | Hex | Rol |
|---|---|---|
| Cordel | `#06110E` | la tinta |
| Jade | `#0B4A3F` | estructura |
| Nudo | `#4EC49F` | confirma |
| Lana | `#F2EFE6` | respira |
| Cochinilla | `#9E1B32` | **rechaza — y nada más** |

La cochinilla tiene un solo permiso: decir «rechazado». Si aparece en un
botón o un adorno, deja de significar eso y el sistema pierde su única
señal inconfundible.

Un acento más, y solo uno: **oro `#C8A94E`** para *espera*. Existe porque
«pendiente» no se puede decir con jade sin mentir.

Derivados de trabajo (el mismo hilo, más claro): jade claro `#2F6B5C`,
jade tenue `#EEF5F2`, nudo tenue `#E7F6F0`, cochinilla clara `#E0526A`,
oro tenue `#FBF4E2`. Superficies: fondo `#E8EBEA`, papel `#FFFFFF`, línea
`#E6EAE9`. Tinta secundaria `#5A6A67`, terciaria `#8D9A97`.

**Tipografía:** `Familjen Grotesk` para lo que se lee (700 con tracking
−3% en titulares, 600 en subtítulos). `Chivo Mono` para todo lo que es
cifra o código: folios, importes, RUC, horas, series. En una columna de
números, la alineación es información.

**El símbolo:** un quipu — tres cuerdas, cuatro nudos, sobre retícula de
54. Antes del papel, el Perú llevaba sus cuentas con cuerdas y nudos, y
esa cuenta valía.

**El gesto de la marca, que es lo más importante:** *el nudo se ata cuando
SUNAT acepta.* El estado de un comprobante se dice con la **forma**, no
con el color:

```
Emitido      cuerda suelta       el número se gastó, nada más
En camino    lazada a medias     viajó, sin respuesta todavía
Aceptado     NUDO HECHO          ya no se discute
Rechazado    cuerda cortada      no existió como comprobante
```

Cada uno es una cuerda distinta, no el mismo dibujo pintado de otro color.
Así se distinguen impresos en blanco y negro y para quien no separa el
verde del rojo.

---

### Pantalla 1 · Consola del operador

**Quién la usa:** yo, el que opera MINAT, todos los días desde una laptop.
Necesito saber en treinta segundos qué está roto y en cuál de mis negocios.

**Vistas que tiene:**

- **Hoy** — la cartera entera de un vistazo: cuántos negocios, cuántos
  emitieron, cuánto se facturó (neto: las notas de crédito **restan**),
  y qué requiere acción.
- **Alertas** — la bandeja de trabajo, ordenada por gravedad. Los tipos
  reales son: boletas sin informar en el resumen diario (con días de plazo
  restantes; pasado el plazo es una infracción del cliente), comprobantes
  rechazados por SUNAT con su código, comprobantes que no llegaron a SUNAT,
  certificado por vencer, y negocio que no ha emitido nada.
- **Negocios** — lista con búsqueda. Por cada uno: nombre, RUC, ciudad,
  segmento, emitidos hoy, alertas abiertas, estado operativo.
- **Detalle del negocio** — lo más denso. Ficha, actividad de los últimos
  días, **series y correlativos** (qué folio sigue en cada serie), **tasa
  de IGV editable** (18 % general o 10.5 % especial de restaurantes),
  vigencia del certificado, últimos comprobantes, y el **registro de
  accesos de soporte**: cada vez que abrí sus datos, se los cambié o le
  roté la llave. El negocio ve esa misma lista desde su panel.
- **Comprobantes** — buscador con filtros por fecha, negocio, tipo y
  estado. Cada fila: folio, cliente, importe, hora, estado.
- **Detalle del comprobante** — el documento: emisor, cliente, líneas con
  su IGV, totales, monto en letras, QR, valor resumen, y la constancia de
  SUNAT con su código.

**Casos difíciles que el diseño debe resolver:**

- Una **nota de crédito** no es una venta: resta. Tiene que distinguirse de
  una boleta a simple vista, mostrar a qué documento anula, y su importe
  debe leerse en negativo.
- Un comprobante **aceptado con observaciones** está aceptado — el nudo se
  ató. Las observaciones son otra conversación y no deben hacerlo parecer
  un problema.
- Una alerta de **boletas sin informar** cambia de grave a crítica según
  los días de plazo que queden. Eso tiene que verse.

---

### Pantalla 2 · Caja de MINAT

**Quién la usa:** una cajera de un negocio que no tiene punto de venta
propio, en un mostrador, con gente esperando y a veces sin buena luz.

**La idea de la pantalla:** el pedido se arma **sobre el papel**. A la
izquierda un rollo de 80 mm que es el mismo que sale impreso; a la derecha
lo que se teclea. No hay «vista previa» aparte: lo que ves es lo que se
entrega.

**Lo que se teclea:** código de artículo, descripción, unidad, cantidad,
precio (con IGV incluido, como está en la carta), afectación (gravado,
exonerado, inafecto) y tasa. Datos del cliente: sin documento sale boleta a
consumidor final; con DNI, boleta a su nombre; con RUC, **factura**.

**Lo que hay que ver siempre:** a nombre de quién se emite, el folio que
sigue, la tasa de IGV con la que se está cobrando, y cuánto va del día.

**Casos difíciles:**

- Se emite y **SUNAT tarda 2 a 4 segundos**. La cajera necesita saber que
  algo está pasando sin creer que se colgó.
- Puede fallar de cuatro maneras distintas y cada una se resuelve
  diferente: rechazado por SUNAT (hay que corregir), no llegó a SUNAT (el
  número ya se gastó, queda pendiente), sin conexión (queda en cola), o
  falta un dato (se arregla y se reintenta).
- El papel impreso debe seguir siendo legible **en blanco y negro sobre
  papel térmico**, que no es blanco: tira a hueso y con poco contraste.

---

### Pantalla 3 · El sello en el ticket del local

Los negocios que ya tienen su propio sistema conservan su identidad. En su
ticket, MINAT solo pone un sello discreto de quién da fe: el quipu pequeño
junto al valor resumen. Diseña ese sello para 80 mm, en un solo color,
sabiendo que por debajo de 20 px los nudos se empastan.

---

### Reglas que no se negocian

1. **El estado se dice con la forma**, el color solo acompaña.
2. **Toda cifra en Chivo Mono**, alineada a la derecha, con tabular-nums.
3. **La cochinilla solo rechaza.**
4. **Densidad sobre aire** en la consola: es una herramienta de trabajo
   diario, no una portada. Prefiero ver veinte filas a ver cinco bonitas.
5. **Nada de librerías externas** en la caja: un local en Puno se queda sin
   internet y tiene que poder seguir cobrando.
6. Los textos en castellano peruano, directos. «Sin enviar», no «Pending».

### Lo que no quiero

- Tarjetas grandes con mucho aire y poca información.
- Gradientes, sombras marcadas, esquinas muy redondeadas.
- Iconografía genérica de librería: los íconos salen del mismo cordel que
  el quipu.
- Estados distinguidos solo por color.
- Un sexto color.
