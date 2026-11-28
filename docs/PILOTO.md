# Salir a las pruebas reales: el piloto

El piloto es un negocio real emitiendo comprobantes reales con MINAT, con soporte encima. Esta guía es el paso a paso para el día en que se empieza, para el dueño de MINAT y para quien instala. Lo que dice cada paso lo hace una persona: MINAT no pasa a producción solo, y **producción no se habilita sin la autorización expresa del dueño de MINAT**.

La lista de lo que tiene que estar cumplido antes está en [`RELEASE_CHECKLIST.md`](RELEASE_CHECKLIST.md). Esta guía es el orden en que se hace.

## 1. Lo que consigue el negocio, antes de instalar

| Qué | Para qué | Quién |
|---|---|---|
| RUC dado de alta como emisor electrónico por sistema propio (SEE del contribuyente) | Sin eso, SUNAT rechaza todo lo que se mande | El dueño del negocio, en SUNAT Operaciones en Línea |
| Certificado digital vigente (`.pfx` y su contraseña) | Firmar cada comprobante | El dueño del negocio. Si vende hasta 300 UIT, SUNAT lo da gratis |
| Un **usuario secundario** de Clave SOL con permiso de emisión | Que MINAT mande los comprobantes. Nunca la Clave SOL del titular | El dueño del negocio, en SOL |
| La **tasa de IGV** del negocio, por escrito | Un restaurante MYPE que califica emite con 10.5% en 2026 y 15% desde el 1/1/2027; si no califica, 18%. En la ficha se pone la de hoy y, si corresponde, "15% en 2027", que MINAT aplica solo ese día | El contador |
| Respuesta escrita sobre si MINAT actúa como PSE | Saber si el modelo de negocio necesita un registro propio | Contador o abogado tributario ([`PLAN_COMERCIALIZACION.md`](PLAN_COMERCIALIZACION.md)) |
| Términos del piloto firmados | Quién responde por qué | Las dos partes |

## 2. Instalar en la PC del local

1. **Activar.** Una instalación nueva no abre hasta pegar un código firmado: `python -m scripts.generar_activacion --correo ... --clave ...` (lo genera el dueño de MINAT, con su llave de firma).
2. **Guardar la llave maestra fuera de la PC.** MINAT la genera en el primer arranque, en `MINAT-datos/.env`. Copiarla a un gestor de contraseñas o en papel guardado. Sin ella, el respaldo no se abre en otra PC.
3. **Que no emita nada todavía.** En ese mismo `.env`: `SUNAT_ENV=produccion` y `SUNAT_ALLOW_PRODUCTION=false`. Recién instalada, MINAT está en beta, y una boleta "de prueba" acá dejaría la instalación anotada como de pruebas, sin poder pasar a producción (punto 3 de esta guía). Con esto no emite nada, ni de prueba, hasta el punto 5.
4. **El respaldo.** En `MINAT-datos/.env`: `MINAT_RESPALDO_RUTA` en la carpeta de OneDrive (por ejemplo `C:\Users\<usuario>\OneDrive\MINAT-respaldo`) y `MINAT_RESPALDO_MINUTOS=60`. Después, `MINAT.exe --proteger-respaldo` deja entrar a esa carpeta solo al dueño, a MINAT, al sistema y a los administradores. En producción MINAT no arranca si falta algo de esto: dice qué en una ventana.
5. **El negocio.** En la consola, **Nuevo negocio**, con el RUC y la razón social exactos de la ficha RUC, y su certificado. Después, en su ficha, la Clave SOL del usuario secundario. Las dos quedan cifradas con la llave maestra.
6. **La licencia.** En producción no se emite sin licencia vigente: `python -m scripts.generar_licencia --ruc <RUC> --meses 1` (dueño de MINAT) y pegar el código en la ficha del negocio. La consola avisa 7 días antes de que venza; después hay 5 días de gracia.
7. **La caja.** Desde la ficha del negocio se abre la caja con su llave ya puesta. Las series de producción son B001 y F001, salvo que el negocio ya use otras.
8. **La carta.** La pantalla de restaurante es la misma para cualquier negocio: toma el nombre y el RUC de MINAT y arranca con la carta vacía. Se arma en Caja › Ajustes › Carta ("Añadir plato", con su categoría). Para mostrar el sistema con datos de ejemplo (el Chifa Cuatro Dragones, con su carta completa), se abre en un equipo de pruebas `/local/?ejemplo=chifa`; `?ejemplo=no` lo apaga. Nunca en el equipo del negocio.
9. **Tablets y monitor de cocina.** En cada uno, una vez: instalar la autoridad del local y enlazar el equipo con un código de la consola (*Equipos del salón*). Los pasos están en [`DESPLIEGUE.md`](../DESPLIEGUE.md), "Tablets y celulares del local".

## 3. Probar antes, en otra instalación

Una instalación emite en un solo ambiente. La primera emisión lo anota, y desde ahí MINAT no arranca ni emite en el otro: si una base con comprobantes de beta pasara a producción, el resumen diario podría informarle a SUNAT boletas de prueba como si fueran ventas.

Por eso **las pruebas y el simulacro se hacen con una copia aparte del `.exe`**, en otra carpeta (por ejemplo `C:\MINAT-pruebas`), que tiene sus propios datos. Ahí, con `SUNAT_ENV=beta` y las credenciales públicas de beta:

- emitir con el RUC real del negocio y su certificado: boleta, factura, nota de crédito y el resumen del día;
- comprobar que la razón social, la dirección y el ticket impreso salen bien;
- si se puede, provocar un rechazo y una observación de beta, para ver la alerta y los pasos que da la consola.

La instalación del piloto (paso 2) empieza directamente en producción y su base no tiene nada de prueba.

## 4. El simulacro con la cajera (media hora, en la instalación de pruebas)

Con la cajera y el dueño, en este orden:

1. Una venta normal con boleta: el ticket sale y en **Hoy** aparece como nudo hecho.
2. Una factura a un cliente con RUC.
3. **Cortar el internet** (apagar el wifi de la PC o desenchufar el router) y vender una boleta: sale el ticket y queda pendiente. Volver a conectar: en menos de 5 minutos MINAT la manda sola y pasa a aceptada. Nadie la vuelve a emitir.
4. Anular una venta con nota de crédito.
5. Cerrar la caja: sale el resumen diario.
6. El salón: el mozo toma un pedido en la tablet, la cocina lo ve, la caja lo cobra. Apagar el wifi de la tablet, tomar otro pedido, volver a encenderlo: el pedido llega.
7. Repasar con ellos [`CONTINGENCIA.md`](CONTINGENCIA.md): qué hacer si se cae el internet, si SUNAT rechaza algo, si MINAT no abre, si se pierde la PC.

Se marca hecho en `RELEASE_CHECKLIST.md` cuando la cajera hizo cada paso ella misma.

## 5. Habilitar producción (con la autorización del dueño de MINAT)

1. En `MINAT-datos/.env` de la instalación del piloto, `SUNAT_ALLOW_PRODUCTION=true` (el `SUNAT_ENV=produccion` ya estaba desde la instalación). Reiniciar MINAT.
2. Si abre, la revisión de la instalación quedó en `REVISION.txt`: no tiene que haber nada GRAVE.
3. **Emitir una sola boleta real de una venta chica** y buscarla en la consulta de comprobantes de SUNAT. Si aparece, el circuito está cerrado.
4. Al cerrar ese día, comprobar en la consola que el resumen diario quedó aceptado.
5. Recién entonces, el resto del local.

## 6. Cada día del piloto

- **Alertas**, al abrir y al cerrar: una crítica se atiende ese mismo día. Las de la Clave SOL y las de archivos que SUNAT no pudo leer no se resuelven solas.
- **Hoy**: lo emitido, lo aceptado, lo pendiente y lo rechazado.
- Una vez por semana, soporte mira `REVISION.txt` y que la última foto del respaldo sea del día.

## 7. Cómo volver atrás

**Dejar de emitir en producción.** Primero, que no quede nada pendiente ni boletas sin resumen (Alertas vacía): lo ya emitido hay que terminar de informarlo, con su plazo. Después, `SUNAT_ALLOW_PRODUCTION=false` en `MINAT-datos/.env` y reiniciar: MINAT deja de emitir y de mandar. Lo emitido queda guardado, se consulta y se exporta igual. Si el negocio vuelve a su sistema anterior, **con otra serie**: dos sistemas con la misma serie repiten números.

**Volver a la versión anterior de MINAT.** Al actualizarse, MINAT deja la versión que estaba como `MINAT-anterior.exe`, al lado. Para volver: cerrar MINAT y renombrar `MINAT-anterior.exe` a `MINAT.exe`. Si la versión nueva había puesto al día la base, la anterior no la reconoce y no arranca: en ese caso, además, reponer la copia de la base de antes de actualizar, que MINAT deja en `MINAT-datos/data/archivo/antes-de-actualizar-*.db`, y llamar a soporte antes de emitir.

**Si se pierde la PC.** `MINAT.exe --restaurar` en la nueva, con la llave maestra guardada ([`DESPLIEGUE.md`](../DESPLIEGUE.md), "Si el equipo del local se pierde").

## 8. Soporte durante el piloto

Se acuerda antes de empezar y se deja escrito acá:

| Quién | Contacto | Horario | Para qué |
|---|---|---|---|
| Soporte MINAT | (completar) | (completar) | MINAT no abre, alertas que no se resuelven, restaurar |
| Dueño del negocio | (completar) | (completar) | Renovar el certificado, la Clave SOL, autorizar cambios |
| Contador | (completar) | (completar) | Declaración del mes, dudas sobre un comprobante |
