"""MINAT Central: ver las instalaciones de todos los locales desde un sitio.

Cada local corre su propio MINAT, con su certificado y sus comprobantes en
su propia máquina. Eso es deliberado y no cambia: el negocio emite con lo
suyo, desde lo suyo.

Lo que este módulo agrega es **verlas todas a la vez**. Cada instalación
manda hacia afuera, cada tantos minutos, un resumen de cómo le va: cuántos
comprobantes emitió, qué alertas tiene, cuándo vence su certificado, si le
quedó cola sin enviar y con qué versión está corriendo.

Dos límites, escritos acá para que no se crucen por descuido:

1. **Solo viaja el resumen.** Ni el certificado, ni las llaves, ni los XML,
   ni los datos de los clientes del local. Si algún día alguien necesita
   agregar un campo, la pregunta es si sobreviviría a que le pregunten qué
   hace ese dato fuera del local.

2. **El central mira, no cobra.** Puede ver el estado y ayudar a reparar
   —reintentar una cola trabada, avisar de un certificado por vencer—, pero
   no emite por cuenta de nadie. Emitir desde acá sería emitir nosotros, y
   eso es otra figura ante SUNAT.
"""
