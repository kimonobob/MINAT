# MINAT

**MINAT** — **M**otor **I**ntegrado de **N**egocios y **A**utomatización **T**ributaria.

Plataforma modular en Python/FastAPI que prepara la base para facturación electrónica (SUNAT - Perú), gestión comercial y automatización tributaria. Esta etapa inicial entrega únicamente la infraestructura base: configuración por entorno, conexión a base de datos y endpoints de salud.

## Tecnologías

- Python 3.13 (con el que se prueba y el que lleva el `.exe`; el código sigue andando en 3.10)
- FastAPI + Uvicorn
- Pydantic / pydantic-settings
- SQLAlchemy 2.x (SQLite en desarrollo, listo para PostgreSQL)
- Alembic, para las migraciones de la base
- pytest

## Estructura

```
minat/
├── app/
│   ├── main.py                    # Aplicación FastAPI
│   ├── core/config.py             # Configuración por variables de entorno
│   ├── api/routes/                # health.py, tributacion.py
│   ├── tributacion/
│   │   ├── domain/                # Modelo tributario en Decimal puro
│   │   │   ├── money.py           # Redondeo centralizado y tipo sin float
│   │   │   ├── tiempo.py          # Fecha/hora de emisión en hora peruana
│   │   │   ├── enums.py           # Catálogos SUNAT 01, 02, 06, 07, 51
│   │   │   ├── empresa.py cliente.py producto.py
│   │   │   └── item.py comprobante.py totales.py documentos.py
│   │   ├── services/              # tax_calculator.py, document_validator.py
│   │   └── sunat/                 # UBL 2.1
│   │       ├── catalogos.py       # Namespaces y códigos oficiales
│   │       ├── numero_letras.py   # Leyenda 1000 (monto en letras)
│   │       └── xml_builder.py     # Generador del XML
│   ├── empresas/ productos/ clientes/ ventas/    # reservados
├── tests/                         # 100 tests con pytest
├── data/                          # Base SQLite local
└── storage/                       # xml/ cdr/ pdf/ certificates/
```

## Puesta en marcha

```bash
# 1. Entorno virtual
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate       # Linux/Mac

# 2. Dependencias
pip install -r requirements.txt

# 3. Configuración
copy .env.example .env          # Windows
cp .env.example .env            # Linux/Mac

# 4. Servidor
python run.py

# 5. Tests
pytest

# 6. Calidad de codigo
pip install -r requirements-dev.txt
ruff check .
ruff format .
```

## Documentación interactiva (Swagger)

Con el servidor activo:

- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

## Endpoints actuales

| Método | Ruta                            | Descripción                        |
|--------|---------------------------------|------------------------------------|
| GET    | `/`                             | Información general del API        |
| GET    | `/api/v1/health`                | Estado del servicio                |
| POST   | `/api/v1/tributacion/calcular`  | Cálculo tributario de un comprobante (desarrollo) |
| POST   | `/api/v1/tributacion/xml`       | XML UBL 2.1 del comprobante, sin firmar           |
| POST   | `/api/v1/tributacion/xml/firmado` | XML UBL 2.1 firmado digitalmente (XAdES-BES)    |
| POST   | `/api/v1/tributacion/enviar`    | Calcula, firma, empaqueta y envía a SUNAT         |
| POST   | `/api/v1/tributacion/resumen`   | Envía el resumen diario de boletas; devuelve ticket |
| GET    | `/api/v1/tributacion/ticket/{ticket}` | Consulta un envío asíncrono y trae el CDR   |
| GET    | `/api/v1/panel/hoy`             | Cómo va el día: emitido, facturado y qué falló    |
| GET    | `/api/v1/panel/comprobantes`    | Listado con filtros de fecha, tipo y estado       |
| GET    | `/api/v1/panel/comprobantes/{serie}-{numero}` | Un comprobante con lo que dijo SUNAT |
| GET    | `/api/v1/panel/alertas`         | Lo que requiere acción, por gravedad              |

## Motor tributario

Módulo `app/tributacion/` — modelo interno independiente de SUNAT, funciona y se prueba sin Internet.

- **Tipos de comprobante**: códigos SUNAT catálogo 01 (`01` Factura, `03` Boleta). Serie electrónica `F###` / `B###`; la factura exige cliente con RUC.
- **Afectación IGV**: catálogo 07 (`10` gravado, `20` exonerado, `30` inafecto, `40` exportación). Siempre explícita por ítem. Ojo: ese `10` es el código de afectación, no un porcentaje.
- **Tasa de IGV**: configurable, en dos niveles. Cada negocio tiene la suya (`negocios.tasa_igv`, `18.00` al darse de alta) y la aplica a todo lo que emite; un ítem puede traer su propia `tasa_igv` y entonces manda el ítem. La cambia el operador —no la caja— con `PUT /api/v1/maestro/negocios/{ruc}/tasa-igv`, y solo rige para lo que se emita desde ese momento.
- **Decimal siempre**: ningún importe usa `float`. Entradas como `"30.00"`, cálculos con precisión completa y redondeo final centralizado en `domain/money.py` (`0.01`, `ROUND_HALF_UP`). Los precios unitarios son **precio final con impuestos**: MINAT deriva base e IGV en el backend (`TaxCalculator`), nunca confía en totales externos.
- **Endpoint de prueba**: `POST /api/v1/tributacion/calcular` recibe el borrador del comprobante (emisor, establecimiento, cliente e ítems) y devuelve ítems detallados (valor de venta, IGV) más totales acumulados por tipo de operación. Los Decimals se serializan como string.

Ejemplo de ítem:

```json
{
    "codigo": "P001",
    "descripcion": "Lomo Saltado",
    "unidad_medida": "NIU",
    "cantidad": "1",
    "precio_unitario": "118.00",
    "afectacion_igv": "10",
    "tasa_igv": "18.00"
}
```

→ `valor_venta: "100.00"`, `igv: "18.00"`, `importe_total: "118.00"`.

- **Magnitudes por ítem**: cada `ItemCalculado` expone el par que SUNAT exige por línea —
  `precio_unitario` (precio de venta unitario **con** impuestos) y `valor_unitario` (valor de
  venta unitario **sin** impuestos). El valor unitario se redondea a 10 decimales porque SUNAT
  admite el formato `n(12,10)` en `cbc:PriceAmount`; los importes siguen a 2 decimales.
- **Descuentos**: se ingresan sobre el precio final (lo natural en caja) y el motor los desagrega
  en `descuento_valor_venta` + `descuento_igv`, porque SUNAT expresa el descuento sobre el valor
  de venta. Los totales conservan ambas lecturas: `total_descuentos` (bruto, para el ticket) y
  `total_descuentos_valor_venta` (para el XML).
- **Totales alineados a UBL 2.1**: `total_valor_venta` → `cbc:LineExtensionAmount`,
  `total_precio_venta` → `cbc:TaxInclusiveAmount`, `importe_total` → `cbc:PayableAmount`.
  `total_gratuito` queda reservado: las operaciones gratuitas se implementarán más adelante.
- **Correlativo**: limitado a 8 dígitos por serie (`1` … `99999999`).
- **Rechazo de `float` en la frontera**: los campos monetarios usan el tipo `ImporteDecimal`,
  que rechaza cualquier valor `float` antes de que Pydantic lo convierta. Un JSON number como
  `0.1 + 0.2` llega como `0.30000000000000004` y conserva el error binario incluso dentro de un
  `Decimal`. Los importes deben enviarse como texto (`"30.00"`) o como entero; enviar un decimal
  JSON devuelve **422**.
- **Descuento máximo**: debe ser estrictamente menor al importe bruto del ítem. Un ítem que
  queda en cero es una operación gratuita (catálogo 07, códigos 11-17), aún no soportada.
- **Fecha y hora de emisión en hora peruana**: `domain/tiempo.py` fija UTC-5 (Perú no aplica
  horario de verano) en lugar del reloj del servidor. En un VPS en UTC, todo comprobante emitido
  después de las 19:00 hora peruana saldría fechado al día siguiente y SUNAT lo rechazaría.
- **Tests**: `pytest` ejecuta la suite completa (dominio, validaciones, cálculo y endpoint).

### Decisión pendiente para el Hito 3

Cuando hay descuento sobre un ítem gravado, el motor prioriza que el comprobante cuadre al
céntimo en caja: `valor_venta + igv == importe_final` siempre es exacto. Como consecuencia,
`valor_unitario × cantidad − descuento_valor_venta` puede diferir en un céntimo de `valor_venta`
(ejemplo: 2 × 30.00 con descuento 6.00 → 45.76 frente a 45.77). SUNAT tolera esa diferencia en la
validación de línea, pero la decisión debe revisarse explícitamente al generar el XML.

## Seguridad

- Nunca commitear `.env`, certificados ni credenciales SUNAT.
- Los certificados van en `storage/certificates/` (excluido de Git).
- `.env.example` contiene solo valores de ejemplo.


## XML UBL 2.1 (Hito 3)

Módulo `app/tributacion/sunat/` — convierte un `ComprobanteCalculado` en el XML que
espera SUNAT. **No firma**: deja `ext:UBLExtensions` vacío, que es exactamente donde
el Hito 4 insertará `ds:Signature`.

Todo lo transcrito proviene de la *Guía de Elaboración de Documentos XML - Boleta
Electrónica UBL 2.1* (SUNAT, v1.0, mayo 2017) y del Anexo N.° 8 "Catálogo de códigos".
No hay ningún código inventado.

- **`catalogos.py`** — namespaces, URIs de catálogo y el mapeo afectación → tributo
  (catálogo 05): gravado `1000/IGV/VAT`, exonerado `9997/EXO/VAT`, inafecto
  `9998/INA/FRE`, exportación `9995/EXP/FRE`.
- **`numero_letras.py`** — leyenda 1000 (catálogo 52). Reproduce el ejemplo de la
  guía: `1858.59` → `SON MIL OCHOCIENTOS CINCUENTA Y OCHO CON 59/100 SOLES`. Falla si
  la leyenda excede los 100 caracteres de `cbc:Note` (an..100).
- **`xml_builder.py`** — construye el árbol siguiendo el **orden literal** del ejemplo
  oficial; UBL es sensible al orden y un elemento fuera de secuencia invalida el XSD.
  Hay un test que fija esa secuencia completa.

Nombre de archivo SUNAT: `RUC-TipoDocumento-Serie-Correlativo.xml`, por ejemplo
`20123456789-03-B001-00000001.xml`.

### Decisiones tomadas y por qué

- **Encoding UTF-8.** El ejemplo de la guía de 2017 declara `ISO-8859-1`. MINAT emite
  UTF-8, que es lo que usan las implementaciones actuales y no se rompe con caracteres
  fuera de Latin-1. Confirmar contra SUNAT beta en el Hito 5.
- **Correlativo con 8 dígitos** en `cbc:ID` (`B001-00000001`), siguiendo el formato
  `NNNNNNNN` de la tabla normativa. El ejemplo de la guía muestra `BC01-3652` sin
  rellenar; la tabla manda.
- **`cbc:AllowanceTotalAmount` siempre en 0.00.** Es el total de descuentos *globales*
  del comprobante. Los descuentos por ítem viajan en cada
  `cac:InvoiceLine/cac:AllowanceCharge`; en el propio ejemplo oficial una boleta con
  5% de descuento por línea declara `AllowanceTotalAmount` en 0.00. MINAT todavía no
  tiene descuento global.
- **`cbc:TaxableAmount` a nivel de línea**, presente en el ejemplo de la sección 40 de
  la guía aunque el ejemplo resumido del anexo lo omita.

### Reglas de entrada

- **Longitudes SUNAT verificadas.** Razón social y nombres comerciales `an..100`,
  descripción del ítem `an..250`, código de producto `an..30`, código de producto
  SUNAT `n8`. Exceder cualquiera de ellas devuelve 422 en vez de generar un XML que
  el XSD de SUNAT rechazaría.
- **Campos desconocidos se rechazan** (`extra="forbid"` en todos los modelos de
  entrada). Enviar `descuentos` en lugar de `descuento` aplicaría cero rebaja sin
  avisar; ahora falla. Por lo mismo, un `totales` enviado desde el frontend ya no se
  ignora en silencio: se rechaza.
- **Forma de pago.** `cac:PaymentTerms` con `Contado`, obligatorio en facturas desde
  el 01/09/2021 (RS 193-2020/SUNAT). La guía XML de 2017 es anterior a esa norma y no
  lo documenta. La boleta no está alcanzada, así que no lo emite. El crédito exige
  declarar saldo y cuotas: se implementará cuando exista el caso de uso.

### Coherencia de línea: un céntimo, dentro de tolerancia

Con descuento sobre un ítem gravado, MINAT prioriza que **caja cuadre exacto**
(`valor_venta + igv == importe_final` siempre). El costo es que
`valor_unitario × cantidad − descuento` puede diferir en un céntimo de
`LineExtensionAmount`.

Las reglas de validación de SUNAT (30.07.2026) resuelven la duda: las
comprobaciones de coherencia de importes se evalúan **con una tolerancia de ±1**
(una unidad de moneda entera). Un céntimo entra con enorme holgura. Aun así hay un
test que acota la diferencia a `≤ 0.01` sobre casos límite, para enterarnos aquí si
alguna vez creciera.

### Validación contra el XSD oficial

`tests/test_xsd_oficial.py` valida el XML generado contra los esquemas oficiales
(`schemas/ubl21/`, del "Archivo XSD 2.1" del 28/02/2022). Es la prueba estructural
más fuerte posible sin conectarse: si el documento no pasa el esquema, SUNAT lo
rechaza sin mirar el contenido tributario.

Se cubren boleta simple, boleta con gravado/exonerado/inafecto y descuento, factura
con forma de pago, cliente genérico, moneda extranjera, 20 líneas y cantidad decimal.

Un comprobante **sin firmar no valida**, y es correcto: `ext:ExtensionContent` no
admite estar vacío. Las pruebas insertan una firma de mentira con la forma que exige
xmldsig para poder verificar todo lo demás; el Hito 4 pondrá la real en ese lugar.
Hay un test que fija esa expectativa para que nadie confunda el XML del Hito 3 con un
documento listo para enviar.

### Correcciones que solo aparecieron en las reglas de validación

La guía XML de 2017 sigue siendo la vigente para la estructura, pero las **reglas de
validación actualizadas al 30.07.2026** contradicen su ejemplo en dos puntos:

- **`cbc:AllowanceTotalAmount` no se emite** (ERROR 2065: "distinto de cero"). Solo
  acumula descuentos que *no* afectan la base imponible — los de línea con motivo
  `'01'` y los globales `'03'`. MINAT solo produce descuentos `'00'`, así que el total
  sería siempre cero. El ejemplo de la guía lo declara en `0.00` y hoy sería rechazado.
- **El descuento de línea declara su motivo** (ERROR 3073: `AllowanceChargeReasonCode`
  es obligatorio, catálogo 53). MINAT usa `'00'`, el descuento que sí afecta la base,
  que es exactamente lo que hace al rebajar el valor de venta.

### Pendiente de verificar antes de producción

La letra de categoría de `cac:TaxCategory/cbc:ID` (UN/ECE 5305) está confirmada en la
guía **solo para gravado** (`S`). Los valores `E` (exonerado), `O` (inafecto) y `G`
(exportación) provienen de la semántica UN/ECE 5305 y del uso estándar del mercado
peruano. Se confirman contra SUNAT beta en el Hito 5.



## Firma digital XAdES-BES (Hito 4)

`app/tributacion/sunat/firma.py` coloca la firma dentro del contenedor que el
Hito 3 dejó vacío:
`/Invoice/ext:UBLExtensions/ext:UBLExtension/ext:ExtensionContent/ds:Signature`.

Es una firma **enveloped**: la referencia apunta al documento completo con `URI=""`
y una transformación `enveloped-signature` que excluye la propia firma del cálculo.
El mensaje del ERROR 2090 de SUNAT confirma que el URI "debe estar vacío".

### Los tres detalles donde mueren las implementaciones

1. **Canonicalización.** El digest se calcula sobre **C14N 1.0**
   (`REC-xml-c14n-20010315`), no sobre el texto del XML. Se usa `lxml`, que
   implementa esa versión. `xml.etree.canonicalize` de la stdlib es **C14N 2.0** y
   produce octetos distintos: firmar con ella da una firma que SUNAT rechaza.
2. **Qué se digiere.** La transformación enveloped excluye el `ds:Signature`. MINAT
   lo replica quitando la firma de una copia del árbol antes de canonicalizar, que es
   exactamente lo que hará el validador.
3. **Orden de operaciones.** El `DigestValue` se calcula y escribe **antes** de
   canonicalizar `ds:SignedInfo`, porque vive dentro de él. `SignatureValue` y
   `KeyInfo` se agregan después y no alteran el digest.

### Algoritmo

Por defecto **SHA-1** (`rsa-sha1` + `sha1`), que es el del ejemplo oficial de SUNAT y
el que usa el grueso del mercado peruano. Las reglas de validación no restringen el
algoritmo: solo exigen que los atributos existan. `SHA256` está implementado y
probado, para intentar la migración contra beta en el Hito 5.

### Certificado para desarrollar sin gastar

SUNAT solo acepta certificados de una entidad acreditada **en producción**. Para
desarrollar y para beta, MINAT genera uno autofirmado:

```bash
python -m scripts.certificado_pruebas --ruc 20123456789
```

Deja el `.pfx` en `storage/certificates/` (excluido de git) e imprime las dos líneas
que hay que poner en el `.env`. Ni el certificado ni la contraseña se versionan nunca.

### Qué garantizan las pruebas

`tests/test_firma.py` cubre carga del `.pfx` y errores claros de contraseña o ruta,
presencia de **todos** los tags que exigen los errores 2085 a 2101, `URI` vacío,
base64 sin saltos de línea, y lo esencial: **alterar un importe o una descripción
invalida la firma**.

Y el cierre del círculo: un comprobante sin firmar **no** valida contra el XSD porque
`ext:ExtensionContent` no admite estar vacío; **firmado sí valida entero**.


## Envío a SUNAT (Hito 5)

**MINAT emite comprobantes aceptados por SUNAT.** Verificado contra
`e-beta.sunat.gob.pe`: boleta y factura con descuento, exonerado y tildes, ambas con
`ResponseCode 0` y **cero observaciones**.

La cadena completa: calcular → XML UBL 2.1 → firmar → ZIP → `sendBill` → CDR.

- **`empaquetado.py`** — ZIP con el nombre `RUC-Tipo-Serie-Correlativo.zip` y el XML
  en **ISO-8859-1** (sección 1.4.c del manual del programador). Si el texto trae un
  carácter fuera de Latin-1, falla con un mensaje que dice dónde buscarlo.
- **`cliente_soap.py`** — sobre SOAP con WS-Security UsernameToken. El sobre se arma a
  mano: el servicio tiene una sola operación relevante y una cabecera mínima, así que
  una librería WSDL solo agregaría capas donde depurar.

### Credenciales

En beta, el manual (sección 2.3) publica las credenciales: usuario `[RUC]MODDATOS`,
contraseña `MODDATOS`. Y **no exige un certificado registrado en SUNAT**, por eso el
autofirmado de `scripts/certificado_pruebas` alcanza para toda la cadena.

En producción hay que definir `SUNAT_USER` y `SUNAT_PASSWORD` con una clave SOL
**secundaria** que tenga el perfil de envío de documentos electrónicos.

### Tres cosas que solo se descubren enviando de verdad

1. **La carpeta `dummy` rompe el envío.** La sección 1.3 del manual dice que el ZIP
   lleva "una carpeta de nombre dummy (vacío) y un documento XML". Con ella, SUNAT
   responde `0160 - El archivo XML esta vacio`, tanto si va como entrada de directorio
   como si va de archivo vacío. Sin ella, procesa el documento con normalidad.
2. **El RUC del emisor no va en `PartyTaxScheme`.** El ejemplo de la guía de 2017 lo
   pone ahí y SUNAT responde `1008`. Las reglas vigentes lo piden en
   `cac:PartyIdentification/cbc:ID@schemeID="6"`, y la razón social en
   `cac:PartyLegalEntity/cbc:RegistrationName`.
3. **El tipo de operación va en `cbc:InvoiceTypeCode@listID`**, no en `cbc:ProfileID`.
   Sin ese atributo, SUNAT responde `3205`. `ProfileID` ya no aparece en ninguna regla.

Y una cuarta, propia del descuento: `AlternativeConditionPrice` debe declarar el
precio **efectivo** `(valor de venta + tributos) / cantidad`, no el de lista. Con
descuento de línea, el de lista dispara `3270`.

### Pruebas

La suite normal no toca la red: las respuestas de SUNAT se simulan. El envío real
está marcado aparte y se ejecuta a propósito:

```bash
pytest            # 287 pruebas, sin red
pytest -m beta    # 3 envíos reales a e-beta.sunat.gob.pe
```


## Lectura del CDR (Hito 6)

`app/tributacion/sunat/cdr.py` convierte la Constancia de Recepción en algo que la
caja pueda usar. Los rangos de códigos vienen de la sección 4.1 del manual del
programador:

| Código | Significado | Consecuencia |
|---|---|---|
| `0` | Aceptado | El comprobante quedó registrado |
| `0100`–`0999` | Excepción de SUNAT | No se informó; se puede reenviar igual |
| `1000`–`1999` | Excepción de formato del contribuyente | No se informó; corregir y reenviar |
| `2000`–`3999` | Rechazo | **No** quedó registrado |
| `4000`+ | Observación | Queda registrado, con advertencias |

Las excepciones llegan como SOAP Fault; los rechazos y las observaciones llegan
dentro del CDR.

### El detalle que va a doler en la caja

En **facturas**, un rechazo deja el correlativo *como usado*. Reintentar con el mismo
número produce un segundo rechazo: hay que emitir un documento nuevo. Por eso
`ConstanciaRecepcion.consume_numeracion(tipo)` existe, y por eso el endpoint devuelve
`reemitir_con_otro_numero` cuando corresponde. En boletas y resúmenes no aplica.

### Respuesta del endpoint

`POST /api/v1/tributacion/enviar` ya no devuelve XML crudo:

```json
{
  "estado": "aceptado",
  "aceptado": true,
  "codigo": "0",
  "descripcion": "La Boleta numero B001-77541262, ha sido aceptada",
  "comprobante": "B001-77541262",
  "observaciones": [],
  "cdr": { "guardado_en": "storage/cdr/R-...zip" }
}
```

Un rechazo responde **422** con el código de SUNAT, su tipo clasificado y el aviso de
si el correlativo quedó quemado.


## Resumen diario de boletas

**Así es como el negocio emite de verdad.** Las boletas no se informan una por una: se
agrupan en un resumen del día, que se envía el mismo día o dentro de los siete
calendario siguientes.

Verificado contra beta: *"El Resumen diario RC-20260823-41870, ha sido aceptado"*.

### El flujo es asíncrono

```
sendSummary  →  ticket  →  getStatus  →  CDR
```

`getStatus` responde `98` (en proceso), `0` (procesado) o `99` (con errores). Solo con
`0` o `99` viene el ZIP de la constancia. Interpretarla usa el mismo `cdr.py` del
Hito 6, sin cambios.

### El resumen NO es un Invoice

Es un documento propio de SUNAT (`SummaryDocuments`) y difiere en cosas que es fácil
pasar por alto:

- **UBL 2.0 y CustomizationID 1.1**, no 2.1 y 2.0 como el comprobante.
- El emisor va con `cbc:CustomerAssignedAccountID` + `cbc:AdditionalAccountID`, no con
  `PartyIdentification`.
- Los totales por tipo de operación viajan como `sac:BillingPayment` repetido,
  distinguidos por `cbc:InstructionID`: `01` gravadas, `02` exoneradas, `03` inafectas,
  `04` exportación, `05` gratuitas.
- Se expresa **siempre en soles**. Una boleta en dólares no entra al resumen y MINAT
  lo rechaza al armarlo.

### Identificación

`cbc:ID` sigue el formato `RC-YYYYMMDD-N` (correlativo de 1 a 5 dígitos) y **debe
coincidir con el nombre del archivo** (ERROR 2220). La fecha del identificador es la
de generación, no la de las boletas: esas van en `cbc:ReferenceDate`.

El puente con la caja es `LineaResumen.desde_comprobante()`: reutiliza los totales que
el motor ya calculó para imprimir el ticket, sin recalcular nada.


## Multiempresa: cada negocio es un inquilino

MINAT atiende a varios negocios sobre **una sola aplicación y una sola base de
datos**. El negocio, la bodega y la pollería corren el mismo código con distinta
configuración. El *segmento* (`restaurante`, `bodega`, …) es un dato del negocio,
nunca una rama del código: si alguna vez hay que bifurcar por segmento, algo se hizo
mal.

### La petición ya no dice quién emite

Antes el RUC del emisor llegaba en el cuerpo del JSON, así que cualquiera podía emitir
a nombre de cualquier empresa. Ahora:

```
Authorization: Bearer minat_...
```

De esa llave sale el negocio, y del negocio salen el **emisor**, el
**establecimiento**, el **certificado** y las **credenciales SOL**. Por eso la entrada
es `SolicitudComprobante` y no `Comprobante`: la caja aporta qué se vendió y a quién;
todo lo demás lo pone MINAT.

La llave se guarda solo como huella SHA-256. Si el negocio la pierde, se emite otra.

### Alta de un negocio

```bash
python -m scripts.alta_negocio --ruc 20123456789     --razon-social "CHIFA CUATRO DRAGONES SAC"     --direccion "Jr. Lima 123" --ubigeo 210101     --departamento PUNO --provincia PUNO --distrito PUNO     --establecimiento 0001 --segmento restaurante
```

Imprime la llave **una sola vez**.

### El correlativo, que es donde se rompen los sistemas

El número ya no viaja en la petición: lo reserva MINAT contra la base. La reserva es
un **UPDATE atómico**, no un `leer, sumar uno, guardar`:

```sql
UPDATE series SET ultimo_numero = ultimo_numero + 1
WHERE negocio_id = ? AND tipo = ? AND serie = ?
RETURNING ultimo_numero
```

Hay una prueba que lanza **20 cobros en paralelo** sobre la misma serie y exige 20
números distintos y consecutivos. Una implementación ingenua falla ahí; esta no.

Dos decisiones deliberadas:

- **El número se consume aunque el envío falle.** Un hueco en la numeración SUNAT lo
  admite; un duplicado lo rechaza.
- **`/calcular` y `/xml` no consumen numeración.** Muestran el número que *tocaría*,
  para que recalcular un pedido no deje huecos.

Y para migrar un negocio que venía de otro proveedor, `fijar_correlativo` continúa la
numeración donde la dejaron: si allá quedó en la 247, aquí sigue en la 248.


## El panel: qué se emitió y qué requiere acción

Hasta aquí MINAT emitía y olvidaba: el CDR quedaba en disco y no había nada que
consultar. La tabla `comprobantes` guarda cada emisión con lo que respondió SUNAT, y
es lo que el frontend lee.

Es además el **registro de ventas** del negocio: cada fila es un comprobante con su
constancia. Ese es el puente natural hacia el servicio contable, y no hay que
construirlo aparte.

### Cuatro estados

| Estado | Qué significa |
|---|---|
| `aceptado` | SUNAT lo registró |
| `aceptado_con_observaciones` | Registrado, con advertencias. **No es un error** |
| `rechazado` | No quedó registrado. Requiere acción |
| `pendiente` | Se emitió y consumió número, pero el envío no llegó a completarse |

El cuarto es el incómodo: el cliente ya se llevó su comprobante y SUNAT no lo tiene.
Antes eso se perdía; ahora queda registrado y genera una alerta crítica.

### Las alertas son reglas, no adivinanzas

Deterministas, auditables y gratis. Un modelo de lenguaje no aporta nada para saber
que una factura fue rechazada —eso es una comparación—; aporta más arriba, redactando
el aviso o priorizando la bandeja.

| Alerta | Gravedad | Por qué |
|---|---|---|
| Boletas sin informar | crítica al acercarse el plazo | A los 7 días es infracción del contribuyente |
| Envío incompleto | crítica | El cliente tiene su comprobante y SUNAT no |
| Comprobante rechazado | alta | No quedó registrado |
| Sin actividad hoy | media | Factura todos los días y hoy no; puede estar caído |

Cada alerta dice **qué hacer**, y distingue lo que la mayoría confunde: una factura
rechazada exige emitir una nueva porque el correlativo quedó quemado; una boleta
rechazada se corrige y se reenvía con el mismo número.

### Aislamiento entre negocios

Toda consulta parte del `negocio.id` que resolvió la llave. Hay pruebas que verifican
que un negocio no ve los comprobantes de otro ni pidiéndolos por número: responde 404,
no el dato ajeno.

## Fuentes oficiales

Todo lo tributario de este proyecto sale de <https://cpe.sunat.gob.pe/guias-y-manuales>:

| Documento | Versión usada |
|---|---|
| Guía de Elaboración de Documentos XML — Boleta Electrónica UBL 2.1 | v1.0, mayo 2017 |
| Guía de Elaboración de Documentos XML — Factura Electrónica UBL 2.1 | v1.0, mayo 2017 |
| Reglas de validación | actualizado al 30.07.2026 |
| Archivo XSD 2.1 | 28/02/2022 |
| Anexo N.° 8 — Catálogo de códigos | RS 245-2017 |
| Manual del programador (SEE - Sistemas del Contribuyente) | vigente |
| Guía XML — Resumen diario de boletas y notas electrónicas | v2.0 |
| Servicios Web disponibles (beta y producción) | vigente |

Las guías XML son las que SUNAT publica hoy como vigentes; las **reglas de validación**
se actualizan mucho más seguido y mandan sobre los ejemplos de las guías cuando hay
contradicción. Conviene revisarlas antes de cada hito.
