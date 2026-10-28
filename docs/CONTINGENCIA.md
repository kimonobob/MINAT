# Qué hacer cuando algo falla en el local

Esta guía es para el dueño del negocio, la cajera y quien da soporte de MINAT. Dice qué hace MINAT solo, qué tiene que hacer una persona y en qué plazo. Se repasa con la cajera el día que se instala, no el día que se cae el internet.

## La regla que no cambia

**Se sigue vendiendo.** MINAT guarda cada comprobante antes de mandarlo a SUNAT. Si el envío falla, el comprobante existe, tiene su número y su ticket impreso vale como representación. Queda **pendiente** y MINAT lo vuelve a mandar solo, cada 5 minutos, con el mismo número.

**Pendiente no es aceptado.** Mientras SUNAT no lo reciba, no está informado. Nadie le dice al cliente que "ya está en SUNAT" si la pantalla dice pendiente.

**No se emite dos veces la misma venta.** Si un comprobante quedó pendiente, no se emite otro para la misma venta "por si acaso": serían dos comprobantes y uno sobra.

## Los plazos

| Comprobante | Plazo para que SUNAT lo reciba | Si se pasa |
|---|---|---|
| Boleta | Va en el resumen diario: hasta 7 días calendario desde el día siguiente a su emisión | Es infracción del negocio |
| Factura, y la nota que la corrige | Hasta 3 días calendario desde el día siguiente a su emisión (R.S. 000003-2023/SUNAT) | Deja de ser factura electrónica, aunque el cliente la tenga |

MINAT avisa en **Alertas** antes de que venzan: la factura, el último día; las boletas, dos días antes.

## Si se cae el internet

1. Se sigue vendiendo normal.
2. Cuando vuelve, MINAT manda lo pendiente solo, en menos de 5 minutos.
3. Si a las 2 horas de volver el internet sigue habiendo pendientes en **Alertas**, avisar a soporte.

## Si SUNAT no responde

Lo mismo que sin internet: MINAT reintenta. Si el aviso dice "SUNAT ya lo tiene registrado; falta su constancia", no hay que hacer nada: la constancia llega cuando SUNAT la entrega.

## Si SUNAT rechaza un comprobante

Factura o boleta, es lo mismo: **ese número queda gastado y el rechazado no se reenvía**. Se corrige el dato que dice SUNAT y se vuelve a cobrar la venta: MINAT emite un comprobante nuevo, con otro número. La ficha del comprobante en la consola dice qué contestó SUNAT y estos mismos pasos.

Si no está claro qué dato está mal, avisar a soporte antes de emitir de nuevo.

## Si la alerta dice que SUNAT no acepta el usuario SOL

Esos comprobantes quedan pendientes (no están informados), pero MINAT **no los reenvía solo**: con la clave mal, cada intento es un ingreso fallido que puede trabar al usuario SOL. Hay que revisar el usuario secundario y su Clave SOL en la ficha del negocio y, ya corregidos, apretar **Reintentar** en Alertas. Los plazos siguen corriendo: se atiende ese mismo día.

Lo mismo con la alerta "SUNAT no pudo leer" un comprobante: reenviar el mismo archivo daría lo mismo. Se avisa a soporte.

## Todos los días, al cerrar caja

1. El resumen diario de boletas sale solo. Si falla, la alerta lo dice.
2. Mirar **Hoy**: lo emitido, lo aceptado ("nudo hecho"), lo pendiente y lo rechazado.
3. Mirar **Alertas**. Una alerta roja (Crítica) se atiende ese mismo día.

## Cada mes

- Correr `python -m scripts.revisar_produccion` (soporte), sobre todo por el vencimiento del certificado.
- El contador declara con las ventas del mes (pantalla **Contabilidad**). MINAT emite e informa; **la declaración y el pago son del negocio y su contador**.

## Si MINAT no abre y dice que no está listo

En producción, MINAT no atiende si falta algo que no se puede dejar para después (el respaldo, la llave maestra) o si la base no se pudo poner al día. En vez de la consola muestra una ventana con lo que falta. **No se instala otro MINAT ni se emite desde otro sistema con la misma serie**: se repetirían números. Se llama a soporte, que lo arregla en el `.env` de `MINAT-datos` siguiendo lo que dice la ventana, y se vuelve a abrir MINAT.

## Si se pierde una tablet o se va alguien

En la consola, ficha del negocio › **Equipos del salón**, apretar **Quitar** en ese equipo. Deja de entrar en el acto; los demás siguen igual. Para una tablet nueva se da otro código.

## Si se apaga la PC de la caja un rato

El mozo y la cocina dejan de verse, porque se sincronizan por MINAT en esa PC. Cada tablet sigue tomando pedidos con lo suyo y lo sube apenas MINAT vuelve; mientras tanto, que una sola persona atienda cada mesa. Si se cae solo el internet, el salón no se entera: lo único que espera es el envío a SUNAT.

## Si la PC de la caja no prende o se pierde

1. **No instalar MINAT de cero y ponerse a emitir.** Empezaría la numeración otra vez y repetiría números que SUNAT ya tiene.
2. Llamar a soporte. Con el respaldo de OneDrive y **la llave maestra que se guardó al instalar**, se restaura en otra PC con el mismo `MINAT.exe --restaurar`, sin instalar nada más (`DESPLIEGUE.md`, "Si el equipo del local se pierde"). La restauración adelanta las series hasta el último número que hay en el respaldo.
3. Mientras tanto, si hay que vender, se vende con comprobantes que se registren después siguiendo la indicación del contador. MINAT no emite comprobantes de contingencia en papel.

Sin la llave maestra, la foto de la base no se abre: por eso se guarda fuera de la PC el día de la instalación.

## Si el certificado digital está por vencer

MINAT avisa 30 días antes. El dueño lo renueva con su Clave SOL (si vende hasta 300 UIT, SUNAT lo da gratis) y soporte lo carga en la consola. Con el certificado vencido, no se puede emitir nada.

## Quién hace qué

| Quién | Qué |
|---|---|
| Cajera | Vende, entrega el ticket, no emite dos veces la misma venta, avisa si ve pendientes o rojo |
| Dueño | Mira Alertas cada día, renueva el certificado, guarda la llave maestra, autoriza pasar a producción |
| Contador | Declara y paga cada mes (Formulario 621), con las ventas de Contabilidad más las compras |
| Soporte MINAT | Atiende alertas que no se resuelven solas, revisa la instalación cada mes, restaura si se pierde la PC |

## Dónde queda la evidencia

Cada XML firmado y cada constancia de SUNAT (CDR) quedan en la PC (`storage/`) y en el respaldo de OneDrive, apenas se emiten. Cada cambio de estado de un comprobante queda en su historial, en la consola. Si SUNAT o un cliente preguntan por un comprobante, ahí está la prueba.
