# Poner MINAT a trabajar

Esta guía es para dejar MINAT emitiendo comprobantes con valor legal. No
explica el sistema —para eso está el [README](README.md)— sino los pasos, en
orden, y lo que se rompe si se salta alguno.

Hay **dos formas de instalarlo**, y la elección no es técnica:

| | En la PC del local | En un servidor tuyo |
|---|---|---|
| Dónde vive el certificado | en el local, del cliente | en tu servidor |
| Quién emite | el negocio, con su software | tú, por cuenta del negocio |
| Qué vendes | el software | el servicio |
| Requisito ante SUNAT | ninguno | se parece a un PSE ([ver abajo](#la-pregunta-que-no-es-tecnica)) |

Las dos usan el mismo código. Empieza por la primera aunque pienses ir a la
segunda: es más simple y no cierra ninguna puerta.

---

## Antes de nada: lo que solo puede conseguir el cliente

MINAT no emite sin esto, y no es programación:

1. **RUC activo** del negocio, afecto a renta de tercera categoría.
2. **Certificado digital tributario.** Si el negocio vende hasta 300 UIT,
   SUNAT le da uno **gratis por 3 años**: entra a SOL con su Clave SOL →
   *Empresas* → *Comprobantes de Pago* → *Certificado Digital Tributario*.
   Si no califica, se compra a una entidad del registro ROPS de INDECOPI.
3. **Usuario SOL secundario** con permiso de facturación electrónica.

El certificado va **a nombre del RUC del cliente**, y lo pide el cliente con
su clave. No es algo que puedas tramitar por él.

> Hasta que tengas esos tres, todo lo demás se prueba contra el ambiente
> **beta** de SUNAT, que acepta certificados de mentira. Lo que se emite ahí
> no tiene valor legal, pero el circuito es idéntico.

---

## Instalación en la PC del local

Es lo que corre hoy en el chifa.

```bash
git clone <el repositorio> C:\minat
cd C:\minat
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
```

En el `.env`:

```ini
APP_ENV=production
APP_HOST=127.0.0.1          # solo esta máquina; nadie entra de fuera
SUNAT_ENV=produccion        # beta mientras pruebas

MINAT_ADMIN_KEY=<genera una>
MINAT_RESPALDO_RUTA=C:/Users/<usuario>/OneDrive/MINAT-respaldo
MINAT_POS_RUTA=C:/ruta/al/sistema-del-local     # si sirves su POS
```

Genera la llave de administración:

```bash
python -c "import secrets; print('minat_admin_'+secrets.token_hex(24))"
```

Da de alta el negocio y carga su certificado:

```bash
python -m scripts.alta_negocio ^
  --ruc 20XXXXXXXXX --razon-social "NOMBRE EXACTO SEGUN RUC" ^
  --nombre-comercial "Como lo conoce la gente" ^
  --direccion "Jr. Ejemplo 123" --ubigeo 210101 ^
  --departamento PUNO --provincia PUNO --distrito PUNO ^
  --segmento restaurante --tasa-igv 18.00 ^
  --certificado "storage/certificates/20XXXXXXXXX.pfx" ^
  --certificado-password "la del certificado"
```

**La llave del negocio se muestra una sola vez.** Anótala: en la base solo
queda su huella.

### Si el local ya emitía antes

Esto tumba a la gente el primer día. Si venía usando otro sistema y quedó en
la boleta 3.418, MINAT tiene que arrancar en la 3.419:

```bash
python -c "
from app.core.database import SesionLocal
from app.negocios.servicio import fijar_correlativo
from app.negocios.modelos import Negocio
from app.tributacion.domain.enums import TipoComprobante
s = SesionLocal(); n = s.query(Negocio).one()
fijar_correlativo(s, n, TipoComprobante.BOLETA, 'B001', 3418)
"
```

Arrancar en 1 con números ya usados hace que SUNAT rechace todo.

### Dejarlo andando solo

```powershell
despliegue\instalar_windows.ps1
```

Registra una tarea que arranca MINAT al encender la computadora, sin ventana
y sin que nadie inicie sesión. Antes de instalar corre la revisión y **se
niega si encuentra algo grave**: instalarlo con un problema solo consigue
que aparezca sin nadie mirando.

---

## Instalación en un servidor

Para atender a varios locales desde un sitio.

### 1. La base

SQLite alcanza para un local. Para varios, PostgreSQL:

```ini
DATABASE_URL=postgresql+psycopg://minat:clave@localhost/minat
```

Verifícalo antes de confiar en él:

```bash
python -m scripts.probar_base --url "postgresql+psycopg://minat:clave@localhost/minat"
```

Prueba lo que de verdad separa un motor de otro: ocho cajas reservando
correlativos en paralelo, decimales exactos, horas que no se corren.

### 2. Cifrar los secretos

**Obligatorio** si el servidor aloja certificados de más de un negocio. Sin
esto, un respaldo filtrado contiene la capacidad de firmar a nombre de tus
clientes.

```bash
python -m scripts.llave_maestra        # genera MINAT_LLAVE_MAESTRA
python -m scripts.cifrar_secretos --aplicar
```

La llave maestra va en el **entorno del servidor**, nunca en la base: lo que
abre los secretos no puede vivir con los secretos. Si se pierde, lo cifrado
con ella no se recupera.

### 3. HTTPS

Sin esto, **la llave de cada negocio viaja en claro por internet**.

```ini
APP_HOST=0.0.0.0
APP_PROXY=true
```

Apunta tu dominio al servidor, ajusta `despliegue/Caddyfile` y arranca Caddy.
Pide y renueva el certificado TLS solo — un certificado vencido deja a todos
los locales sin emitir.

`APP_PROXY=true` hace que la IP real llegue al registro de accesos. **No lo
enciendas sin proxy delante**: cualquiera podría entonces escribir en tu
registro la dirección que quiera.

### 4. Como servicio

```bash
sudo cp despliegue/minat.service /etc/systemd/system/
sudo systemctl enable --now minat
sudo journalctl -u minat -f
```

Corre la revisión antes de servir: si algo está grave, no arranca.

---

## Antes de emitir de verdad

```bash
python -m scripts.revisar_produccion
```

Revisa la instalación, no el código: ambiente, exposición a la red, cifrado,
respaldo escribible, certificados por vencer, comprobantes que no llegaron a
SUNAT y boletas fuera de plazo. Devuelve error si hay algo grave.

Cuando salga limpio, **emite una sola boleta real de una venta chica** y
búscala en la consulta pública de comprobantes de SUNAT. Si aparece, el
circuito está cerrado. Recién entonces, el resto del día.

---

## El día a día

| Cuándo | Qué |
|---|---|
| Al cerrar caja | El resumen diario de boletas sale solo. Si falla, **el día no se cierra**. |
| Cada mañana | Mirar las alertas del panel. Si nadie las mira, no avisan nada. |
| Cada mes | `revisar_produccion`, sobre todo por el vencimiento del certificado. |
| Cada tres meses | `python -m scripts.ensayo_restauracion`: un respaldo que nunca se restauró es una esperanza. |
| Antes de un cambio | `pytest`. Son más de 800 pruebas y tardan unos minutos. |

Con varios locales, el tablero de `/central/` los muestra todos y ordena por
quién necesita atención.

---

## Respaldo y restauración

Con `MINAT_RESPALDO_RUTA` configurada, MINAT respalda solo:

- cada XML y cada constancia, apenas se emiten (`storage/xml`, `storage/cdr`);
- una **foto de la base** cada hora si cambió, y otra al cerrar (`base/`),
  que es donde viven la numeración, los negocios, las cuentas y los
  certificados (`storage/certificates`).

`MINAT_RESPALDO_MINUTOS` cambia la hora (0 = solo a mano). Las fotos
automáticas se podan: quedan las de los últimos dos días, una por día del
último mes y una por mes del último año. Las que sacas a mano no se tocan:

```bash
python -m scripts.respaldar            # foto ahora, revisando el espejo a fondo
python -m scripts.respaldar --listar
```

**La llave maestra no va en el respaldo.** Guárdala aparte al instalar cada
local (ver `docs/SEGURIDAD.md`): sin ella, lo restaurado no abre la
contraseña del certificado ni la Clave SOL.

### Si el equipo del local se pierde

1. En la PC nueva, instala MINAT y **ciérralo** después del primer arranque.
2. En `MINAT-datos/.env`, pon la `MINAT_LLAVE_MAESTRA` que guardaste.
3. Restaura desde la carpeta de respaldo (la de OneDrive, ya sincronizada):

   ```bash
   python -m scripts.restaurar --desde "C:/Users/<usuario>/OneDrive/MINAT-respaldo" ^
     --hacia "C:/Users/<usuario>/AppData/Local/MINAT/MINAT-datos" --reemplazar
   ```

   `--reemplazar` aparta lo que el primer arranque creó en
   `antes-de-restaurar-<fecha>/`; no borra nada. Si no hay Python en esa
   PC, corre el comando desde la tuya, con `--hacia` en una carpeta, y
   copia `data/` y `storage/` a `MINAT-datos`.
4. Lee el informe. "Lista para emitir" quiere decir que la foto coincide con
   su huella, que cada certificado abre y que ninguna serie va a repetir un
   número: si la foto era de antes de las últimas ventas, la restauración
   adelanta la serie hasta el último XML que hay en el respaldo, y lista
   esas ventas para que alguien confirme que llegaron a SUNAT.
5. Arranca MINAT y corre `python -m scripts.verificar_integridad`.

---

## La pregunta que no es técnica

Alojar los certificados de tus clientes y emitir por ellos desde un servidor
central se parece mucho a lo que SUNAT regula como **Proveedor de Servicios
Electrónicos (PSE)**, que desde el 01.07.2021 exige certificación
**ISO/IEC 27001** para inscribirse.

Instalarlo en la PC de cada local, con el certificado del cliente, es otra
figura: software que el contribuyente usa para emitir con lo suyo.

El código es el mismo; lo que cambia es dónde vive el certificado y quién
opera el envío. **Dónde está exactamente la raya en tu caso concreto es una
consulta para un especialista tributario**, y conviene hacerla antes de
cobrarle al primer cliente: cambiarlo después significa reescribir el
despliegue, no el programa.
