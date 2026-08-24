# MINAT

**MINAT** — **M**otor **I**ntegrado de **N**egocios y **A**utomatización **T**ributaria.

Plataforma modular en Python/FastAPI que prepara la base para facturación electrónica (SUNAT - Perú), gestión comercial y automatización tributaria. Esta etapa inicial entrega únicamente la infraestructura base: configuración por entorno, conexión a base de datos y endpoints de salud.

## Tecnologías

- Python 3.10+
- FastAPI + Uvicorn
- Pydantic / pydantic-settings
- SQLAlchemy 2.x (SQLite en desarrollo, listo para PostgreSQL)
- pytest

## Estructura

```
MINAT/
├── app/
│   ├── main.py              # Aplicación FastAPI
│   ├── core/
│   │   ├── config.py        # Configuración por variables de entorno
│   │   └── database.py      # Motor y sesión SQLAlchemy
│   ├── api/routes/          # Endpoints (health)
│   ├── tributacion/         # models/ services/ sunat/  (reservado)
│   ├── empresas/            # reservado
│   ├── productos/           # reservado
│   ├── clientes/            # reservado
│   └── ventas/              # reservado
├── tests/                   # Tests con pytest
├── data/                    # Base SQLite local
└── storage/                 # xml/ cdr/ pdf/ certificates/
```

## Puesta en marcha

```bash
cd MINAT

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

## Motor tributario

Módulo `app/tributacion/` — modelo interno independiente de SUNAT, funciona y se prueba sin Internet.

- **Tipos de comprobante**: códigos SUNAT catálogo 01 (`01` Factura, `03` Boleta). Serie electrónica `F###` / `B###`; la factura exige cliente con RUC.
- **Afectación IGV**: catálogo 07 (`10` gravado, `20` exonerado, `30` inafecto, `40` exportación). Siempre explícita por ítem; la tasa IGV es configurable por ítem (por defecto `18.00`).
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
