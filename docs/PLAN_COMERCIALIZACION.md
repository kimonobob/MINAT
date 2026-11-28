# Plan de comercialización de MINAT

MINAT se vendería por suscripción mensual a negocios peruanos que emiten boletas y facturas electrónicas. Este documento separa lo que ya existe de lo que falta, y lo que hay que verificar con un asesor antes de cobrar a nadie.

**MINAT no está certificado ni acreditado por SUNAT.** No existe evidencia de ninguna acreditación, y no debe decirse lo contrario en ningún material de venta.

## Lo que ya existe para vender

| Pieza | Estado |
| --- | --- |
| Licencia firmada por RUC, con fecha de vencimiento | IMPLEMENTADO (`scripts/generar_licencia.py`) |
| Activación firmada: una instalación nueva no sirve sin código | IMPLEMENTADO |
| Bloqueo suave al vencer: solo se frenan las emisiones nuevas | IMPLEMENTADO (apagado en beta con `MINAT_EXIGIR_LICENCIA`) |
| Actualizaciones firmadas desde GitHub Releases | IMPLEMENTADO |
| Instalador de Windows | IMPLEMENTADO |
| Vista de todos los locales desde el central | IMPLEMENTADO (solo cuentas de MINAT desde `12c32f1`) |

## Planes (propuesta, PENDIENTE)

Los precios no se definen acá: dependen de costos que este documento no conoce (soporte, servidor, certificado).

| Plan | Pensado para | Límites a configurar |
| --- | --- | --- |
| Básico | Un local, una caja | 1 sucursal, 2 usuarios, núcleo de facturación |
| Negocio | Un local con salón o varias cajas | 1 sucursal, 5 usuarios, módulos de su rubro |
| Empresarial | Varios locales | Sucursales y usuarios según contrato, central con reportes |

Hoy la licencia lleva un campo `plan` informativo. Para que los límites se cumplan, la licencia debe declarar módulos, usuarios y sucursales, y el backend debe aplicarlos (ver `ARQUITECTURA_MINAT_1_0.md`). PENDIENTE.

## Cuando vence una suscripción

Lo que hace MINAT hoy, y lo que se mantiene:

- **Se frena solo emitir comprobantes nuevos.**
- **Se puede seguir viendo y exportando todo lo emitido**: el negocio tiene la obligación de conservarlo.
- **Nunca se borra un archivo tributario** por falta de pago.
- **Los pendientes se siguen reintentando** aunque la licencia esté vencida (`reintento.py` no la revisa a propósito): un comprobante ya emitido y no informado es una obligación del negocio, y bloquearlo lo dejaría en infracción por algo que es asunto nuestro.

Lo que falta definir (PENDIENTE):

1. **Aviso previo**: alerta en la consola 15, 7 y 1 día antes del vencimiento.
2. **Período de gracia**: unos días de emisión permitida después de vencer, para que un pago atrasado no deje a un local sin poder cobrar en plena hora punta.
3. **Resumen del día**: si vence a mitad del día, el resumen diario de las boletas ya emitidas tiene que poder enviarse igual. Hoy el resumen no pasa por la licencia; hay que mantenerlo así y probarlo.

## Lista normativa para verificar antes de vender

No es asesoría legal ni tributaria: son las preguntas que un contador y un abogado tienen que responder por escrito antes del primer cobro.

### 1. Venta del software

- [ ] ¿Qué comprobante emite la empresa que vende MINAT por cada suscripción? (factura por servicio)
- [ ] Contrato y términos de uso: quién responde si un comprobante se rechaza, se informa tarde o se pierde
- [ ] Política de privacidad y tratamiento de datos de los clientes de cada negocio

### 2. Emisión a través del SEE del Contribuyente

En el modelo actual, el comprobante lo emite el negocio con su propio certificado, desde su PC.

- [ ] Procedimiento vigente para que cada negocio quede registrado como emisor electrónico con sistema propio
- [ ] Si SUNAT pide alguna validación previa del sistema del contribuyente, y cuál
- [ ] Si el certificado autofirmado vale para producción (no: hace falta un certificado de una entidad acreditada o el que entrega SUNAT; verificar las condiciones vigentes)

### 3. ¿MINAT actúa como PSE?

Esta es la pregunta más importante del modelo de negocio. Hoy la consola de MINAT puede **guardar el certificado y la Clave SOL de cada cliente** y emitir desde la PC del local con ellos.

- [ ] Si administrar certificados y claves de terceros, o firmar y enviar a su nombre, convierte a MINAT en Proveedor de Servicios Electrónicos (PSE), que exige su propio registro ante SUNAT
- [ ] Si la respuesta es sí: registrarse como PSE o cambiar el modelo para que el negocio cargue y custodie sus credenciales sin que MINAT las vea

### 4. OSE

- [ ] Si alguno de los clientes está designado por SUNAT para validar a través de un OSE. En ese caso MINAT tendría que enviar a ese operador y no a SUNAT; hoy no lo hace

### 5. Protección de datos personales

MINAT guarda nombres, DNI y RUC de los clientes de cada negocio, y los datos de sus usuarios.

- [ ] Obligaciones de la Ley de Protección de Datos Personales (Ley 29733) y su reglamento vigente: inscripción de bancos de datos, consentimiento, seguridad, plazos de conservación
- [ ] Quién es el titular del banco de datos (el negocio) y quién el encargado (MINAT), por contrato

### 6. La empresa que vende MINAT

- [ ] Constitución, RUC y régimen tributario de la empresa
- [ ] Obligaciones laborales y contables propias
- [ ] Seguro o respaldo frente a reclamos por daños si un error de MINAT causa una multa a un cliente

## Ruta comercial

1. **Piloto** con el negocio, en producción, una vez cumplida la lista de `RELEASE_CHECKLIST.md`.
2. **Tres a cinco clientes** del mismo rubro, con soporte directo.
3. **Segundo rubro** (tienda o ferretería) cuando el núcleo y el primer módulo estén estables.
