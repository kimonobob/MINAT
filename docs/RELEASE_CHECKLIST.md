# Lista de verificación: antes del piloto y antes de cada versión

Ningún punto se marca por haber escrito código: se marca con la evidencia al lado.

## Antes del piloto con un negocio real

### Técnico

- [x] Suite completa sin fallas (923 aprobadas, 28 de octubre de 2026)
- [x] Las pruebas no tocan datos reales, respaldo ni llave maestra (`conftest.py`, verificado sobre 57 archivos)
- [x] Boleta, factura, nota de crédito y resumen diario aceptados en SUNAT beta (`SUNAT_BETA_PRUEBAS.md`)
- [x] Errores transitorios de SUNAT quedan pendientes, no rechazados
- [x] Reintento con el mismo archivo y el mismo número; no toca lo que está en vuelo
- [x] Integridad de XML y CDR verificable (`python -m scripts.verificar_integridad`)
- [x] Producción con sus candados (`SUNAT_ENV`, `SUNAT_ALLOW_PRODUCTION`, `MINAT_LLAVE_MAESTRA`), y sin gastar números sin respaldo configurado ni sin licencia vigente (`tests/test_ambientes.py`, `tests/test_licencia.py`)
- [x] Red del local cerrada o cifrada: sin pedirlo atiende solo a este equipo; las tablets entran solo por HTTPS con la autoridad propia de la instalación; HTTP desde otro equipo se rechaza fuera de desarrollo (`tests/test_red_segura.py` y prueba de punta a punta con el servidor real, 28/10/2026)
- [x] Una constancia solo se anota si es del comprobante (RUC, serie, número y tipo), en el envío, el reintento y el resumen (`tests/test_identidad_cdr.py`)
- [x] Alerta y control del plazo de 3 días de las facturas (R.S. 000003-2023/SUNAT)
- [x] La foto de la base va cifrada; la base se pone al día sola al arrancar, con copia previa y vuelta atrás (`tests/test_migracion_asistida.py`)
- [x] La consola abre sin internet (React viaja con ella)
- [x] Dependencias revisadas con `pip-audit` y `bandit`, e historial de git sin secretos (`docs/SEGURIDAD.md`, 28/10/2026)
- [ ] Llave de firma fuera de OneDrive y cifrada (`SEGURIDAD.md`)
- [ ] Python 3.12 y `.exe` reconstruido y probado en la PC del local (el `.exe` con estos cambios se construye: verificado el 28/10/2026 en una carpeta aparte; falta probarlo en la PC del local)
- [ ] La autoridad local instalada en cada tablet del local, y la venta recorrida con la cajera desde la tablet
- [x] Respaldo completo: foto de la base cada hora si cambió, más una al cerrar, junto al espejo de XML, CDR y certificados (`app/core/respaldo.py`)
- [x] Ensayo de restauración en una carpeta limpia, con MINAT arrancado en un proceso aparte y comparación byte a byte: **fiel, no se perdió nada** (27 de octubre de 2026, `python -m scripts.ensayo_restauracion`, evidencia en `data/archivo/ensayos/restauracion-20261027-132242.json`). Detalle abajo
- [ ] El mismo ensayo **sin hallazgos**: hoy arrastra los que ya tenía la instalación original (B001-1 y B001-2, dos certificados pisados por las pruebas y la nota de crédito 07-B001-1 suelta). Ver "Ensayo de restauración"
- [ ] Restaurar en otra PC con el `.exe`, siguiendo `DESPLIEGUE.md` ("Si el equipo del local se pierde")
- [ ] La llave maestra de cada local guardada fuera del equipo (gestor de contraseñas o papel en lugar seguro): sin ella, lo restaurado no abre la contraseña del certificado ni la Clave SOL
- [ ] Consulta de CDR probada en producción con un comprobante real
- [ ] Resumen diario en producción con boletas ya enviadas una por una: confirmar que SUNAT lo acepta igual que beta

### Tributario y legal

- [ ] RUC del negocio piloto, inscrito como emisor electrónico con sistema propio
- [ ] Certificado digital válido para producción, cargado en MINAT
- [ ] Usuario secundario de Clave SOL con permisos de emisión, cargado en MINAT (cifrado)
- [ ] Respuesta escrita sobre si MINAT actúa como PSE (`PLAN_COMERCIALIZACION.md`)
- [ ] Contrato y términos del piloto firmados

### Operación

- [x] Procedimiento de contingencia escrito (`docs/CONTINGENCIA.md`)
- [ ] Ese procedimiento repasado con la cajera y el dueño del local, en un simulacro
- [ ] Contacto de soporte y horario acordados
- [ ] Plan de reversión: cómo volver a la versión anterior (la anterior queda en GitHub Releases)
- [ ] Autorización expresa tuya para habilitar producción en esa instalación

## Ensayo de restauración

Corrido el 27 de octubre de 2026 sobre los datos reales del desarrollo y su respaldo en OneDrive. La copia restaurada se armó en una carpeta temporal fuera de la instalación y se borró al terminar; la instalación original no se tocó.

| Qué se comprobó | Resultado |
| --- | --- |
| Foto de la base | `minat-20261027-132242`: 266 KB, 18 KB comprimida, `integrity_check` ok, huella verificada al abrirla |
| MINAT arrancado sobre lo restaurado, en otro proceso, con SUNAT simulado y sin reintento, central ni respaldo | `/` 200 y `/health` 200, versión 0.4.6 |
| Filas de cada tabla contra la foto | Iguales (22 comprobantes, 3 negocios) |
| XML, constancias y certificados, byte a byte contra la instalación | 23 XML, 25 constancias y 3 certificados. Ninguno se perdió |
| Secretos con la llave maestra de esta máquina | Abren los 3 |
| Numeración | B001 de boletas adelantada de 21 a 27 y B001 de notas de crédito de 0 a 1, porque hay XML con esos números (abajo) |

Lo que el ensayo encontró, y nada de esto lo causó la restauración:

- **La copia de B001-3 en el respaldo era la de una prueba.** Restaurar habría traído otro comprobante. La foto a fondo la repuso con la registrada, y la mala quedó al lado como `.anterior-20261027-131650`.
- **B001-1 y B001-2 no tienen el original en ningún lado**: ni el equipo ni el respaldo. Solo el historial de OneDrive.
- **Los certificados de 20123456789 y 20131312955 no abren con su contraseña**: las pruebas los pisaron el 27/10 a las 01:05. Esos negocios no pueden firmar hasta recuperarlos.
- **La nota de crédito 07-B001-1** la dejó una prueba en la carpeta real; la base no la registra.
- **B001-24 a B001-27** están solo en el respaldo: son de antes del `reiniciar` del 25 de agosto. Por eso la restauración adelanta la serie a 27; no son una pérdida.

## Antes de publicar cada versión

1. `python -m pytest`: cero fallas. Una prueba que falla no se marca como omitida para publicar.
2. `python -m ruff check app tests scripts`: limpio.
3. `python -m scripts.congelar_dependencias` y revisar el diff de `requirements-lock.txt`.
4. Auditoría de dependencias (`pip-audit -r requirements-lock.txt`) sin avisos nuevos en paquetes de producción, y `bandit -r app scripts despliegue run.py -ll` sin hallazgos nuevos (las herramientas, en un entorno aparte).
5. Si cambió algo del XML, la firma o el resumen: `SUNAT_ENABLE_LIVE_TESTS=true python -m scripts.pruebas_beta` con los cuatro casos aceptados.
6. Si cambió el esquema: una migración nueva que no reviente si `crear_tablas` ya agregó lo suyo, `REVISION_DEL_ESQUEMA` al día en `app/core/migracion.py` (lo vigila `tests/test_migracion_asistida.py`), `tests/test_migraciones.py` pasando, y una foto de la base (`python -m scripts.respaldar`) antes de aplicarla en cualquier local.
7. Si cambió algo de la base, del almacén o del respaldo: `python -m scripts.ensayo_restauracion` sin fallas.
8. Subir la versión en `pyproject.toml`, `app/core/config.py` y `despliegue/minat_instalador.iss` (`tests/test_version_visible.py` lo vigila).
9. Si se tocó un `.js` o `.css` de la caja, subir su `?v=` para que el local no se quede con el anterior. Si se regenera `app/web/consola/support.js`, repetir el cambio que apunta React a `vendor/`.
10. Publicar con `python -m scripts.publicar_en_github` y probar la actualización en una instalación de prueba antes que en un local.
