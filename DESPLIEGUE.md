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

Es lo que corre hoy en el negocio.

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
APP_HOST=127.0.0.1          # esta máquina; las tablets entran por HTTPS (abajo)
SUNAT_ENV=produccion        # beta mientras pruebas

MINAT_ADMIN_KEY=<genera una>
MINAT_RESPALDO_RUTA=C:/Users/<usuario>/OneDrive/MINAT-respaldo   # obligatorio en producción
MINAT_POS_RUTA=C:/ruta/al/sistema-del-local     # si sirves su POS
MINAT_RED_LOCAL=true        # solo si hay tablets o celulares en el local
```

La app de escritorio (`MINAT.exe`) ya arranca con `APP_ENV=production` sin
configurar nada.

### Tablets y celulares del local

Por defecto MINAT atiende solo a la PC donde corre. Si el local usa tablets
para la caja o los mozos, `MINAT_RED_LOCAL=true` abre una segunda puerta,
**solo por HTTPS** en el puerto 8443 (`MINAT_PUERTO_RED`), con un certificado
propio de esa instalación. Por HTTP plano, la contraseña y la llave de la
caja viajarían en claro por el wifi: fuera de desarrollo, MINAT ya no lo
acepta desde otro equipo.

Al arrancar, MINAT deja en `COMO-CONECTAR.txt` las direcciones y los pasos.
En cada tablet, **una sola vez**:

1. Abrir `https://<IP de la PC>:8443/api/v1/red/confianza.crt` (el navegador
   avisa esa vez: Avanzado > Continuar).
2. Instalarlo como certificado de autoridad (CA). En Android: Ajustes >
   Seguridad > Cifrado y credenciales > Instalar un certificado > Certificado
   de CA. En iPhone o iPad: instalar el perfil y luego Ajustes > General >
   Información > Confianza de certificados.
3. Comprobar que la huella SHA-256 coincide con la de `COMO-CONECTAR.txt`.

Si el router le cambia la IP a la PC, MINAT rehace su certificado solo y las
tablets no se enteran. Si la PC se reemplaza (o se restaura en otra), hay que
repetir los pasos en cada tablet: la autoridad nueva es otra.

Después, **enlazar cada equipo** al salón, también una sola vez. Es lo que
deja que el mozo, la cocina y la caja compartan los pedidos por la red del
local, sin internet (hasta el 28/10/2026 el sistema del local lo hacía por un
servicio en internet; ya no):

1. En la consola, ficha del negocio › **Equipos del salón**: escribir el
   nombre del equipo (*Tablet del mozo*, *Monitor de cocina*, *Caja*) y
   **Dar código**. El código vale una vez y vence a los 15 minutos.
2. En el equipo, abrir `https://<IP de la PC>:8443/local/` (en la PC de la
   caja, `http://127.0.0.1:8000/local/`), tocar el chip de la portada y
   escribir el código en **Enlazar este equipo**.

La llave de cada equipo solo sirve para el salón: no emite comprobantes ni
entra a la consola. Si una tablet se pierde, se le quita el permiso en la misma
lista y deja de entrar en el acto. Al restaurar en otra PC los equipos siguen
enlazados (sus llaves viajan en la base); lo que cambia es la autoridad.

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
APP_PROXY_IPS=127.0.0.1     # la IP del proxy: solo a él se le creen sus cabeceras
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
respaldo escribible y fuera de este disco, licencias, certificados por vencer,
comprobantes que no llegaron a SUNAT, y boletas y facturas fuera de plazo.
Devuelve error si hay algo grave.

En producción, además de los candados (`SUNAT_ENV=produccion`,
`SUNAT_ALLOW_PRODUCTION=true` y la llave maestra), MINAT no gasta un número
sin **respaldo configurado** ni sin **licencia vigente** del negocio. Lo ya
emitido se sigue informando y reintentando igual.

Cuando salga limpio, **emite una sola boleta real de una venta chica** y
búscala en la consulta pública de comprobantes de SUNAT. Si aparece, el
circuito está cerrado. Recién entonces, el resto del día.

El paso a paso completo del primer día con un negocio real, con lo que
consigue el dueño, el simulacro con la cajera y cómo volver atrás, está en
[`docs/PILOTO.md`](docs/PILOTO.md).

---

## El día a día

| Cuándo | Qué |
|---|---|
| Al cerrar caja | El resumen diario de boletas sale solo. Si falla, **el día no se cierra**. |
| Cada mañana | Mirar las alertas del panel. Si nadie las mira, no avisan nada. |
| Cada mes | `revisar_produccion`, sobre todo por el vencimiento del certificado. |
| Cada tres meses | `python -m scripts.ensayo_restauracion`: un respaldo que nunca se restauró es una esperanza. |
| Antes de un cambio | `pytest`. Son más de 900 pruebas y tardan unos minutos. |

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

**La foto de la base va cifrada, y la llave maestra no va en el respaldo.**
Guárdala aparte al instalar cada local (ver `docs/SEGURIDAD.md`): **sin ella
la foto de la base no se abre**, y con ella se van la numeración, los negocios
y las cuentas. El espejo de XML y CDR va sin cifrar.

### Al actualizar MINAT

La base se pone al día sola al arrancar (`app/core/migracion.py`): primero
deja una copia en `data/archivo/antes-de-actualizar-*.db`, después aplica lo
que falte y comprueba que quedó completa e íntegra. Si algo falla, vuelve a
poner la copia y no arranca: el error queda en `arranque.log`. En PostgreSQL
no se migra solo; ahí se corre `python -m scripts.actualizar --aplicar`
después de un respaldo.

El `.exe` trae las migraciones y Alembic adentro. Para poner la base al día
sin abrir la ventana (al actualizar, o para probar una copia):

```bash
MINAT.exe --preparar-base      # 0 si quedó lista; 1 y el motivo en arranque.log si no
```

### Si MINAT no abre y dice que no está listo

En producción, MINAT no atiende si falta algo que no se puede dejar para
después: la llave maestra, el respaldo configurado y escribible, las fotos
automáticas (`MINAT_RESPALDO_MINUTOS`) o permisos cerrados en la carpeta del
respaldo. Tampoco si la base no se pudo poner al día. En vez de la consola
muestra una ventana con lo que falta y cómo se arregla, y lo deja en
`arranque.log`. `run.py` hace lo mismo en la terminal.

Lo demás (un certificado que no abre, boletas atrasadas) no lo frena: se
arregla con la consola abierta y para eso están las alertas. La revisión
completa corre sola en cada arranque y queda en `MINAT-datos/REVISION.txt`.

### Si el equipo del local se pierde

1. En la PC nueva, instala MINAT y **ciérralo** después del primer arranque.
2. En `MINAT-datos/.env`, pon la `MINAT_LLAVE_MAESTRA` que guardaste.
3. Restaura desde la carpeta de respaldo (la de OneDrive, ya sincronizada),
   con el mismo `.exe` y sin instalar nada más:

   ```bash
   MINAT.exe --restaurar --desde "C:\Users\<usuario>\OneDrive\MINAT-respaldo"
   ```

   Restaura en la carpeta de datos de esa instalación. Lo que el primer
   arranque creó queda en `antes-de-restaurar-<fecha>/`; no se borra nada y
   el `.env` no se toca. Sin la llave maestra en el `.env` no hace nada: con
   una llave nueva, lo restaurado no abriría. Con `--foto <nombre>` se elige
   una foto que no sea la más nueva. (Con Python, lo mismo es
   `python -m scripts.restaurar --desde ... --hacia <MINAT-datos> --reemplazar`.)
4. Lee el informe, que se muestra en una ventana y queda en
   `RESTAURACION.txt`. "Lista para emitir" quiere decir que la foto coincide
   con su huella, que cada certificado abre y que ninguna serie va a repetir
   un número: si la foto era de antes de las últimas ventas, la restauración
   adelanta la serie hasta el último XML que hay en el respaldo, y lista
   esas ventas para que alguien confirme que llegaron a SUNAT.
5. Arranca MINAT. La revisión completa de la instalación queda en
   `REVISION.txt`; soporte puede además correr
   `python -m scripts.verificar_integridad`.
6. Repite en cada tablet la instalación de la autoridad: la de esta PC es
   otra. Los equipos del salón siguen enlazados.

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
