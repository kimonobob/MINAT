# Lista de verificación: antes del piloto y antes de cada versión

Ningún punto se marca por haber escrito código: se marca con la evidencia al lado.

## Antes del piloto con un negocio real

### Técnico

- [x] Suite completa sin fallas (784 aprobadas, 27 de octubre de 2026)
- [x] Las pruebas no tocan datos reales, respaldo ni llave maestra (`conftest.py`, verificado sobre 57 archivos)
- [x] Boleta, factura, nota de crédito y resumen diario aceptados en SUNAT beta (`SUNAT_BETA_PRUEBAS.md`)
- [x] Errores transitorios de SUNAT quedan pendientes, no rechazados
- [x] Reintento con el mismo archivo y el mismo número; no toca lo que está en vuelo
- [x] Integridad de XML y CDR verificable (`python -m scripts.verificar_integridad`)
- [x] Producción con tres candados (`SUNAT_ENV`, `SUNAT_ALLOW_PRODUCTION`, `MINAT_LLAVE_MAESTRA`)
- [ ] Llave de firma fuera de OneDrive y cifrada (`SEGURIDAD.md`)
- [ ] Python 3.12 y `.exe` reconstruido y probado en la PC del local
- [ ] Ensayo de restauración: copiar `data/` y `storage/` de un respaldo a una PC limpia, arrancar y pasar `verificar_integridad` sin hallazgos
- [ ] Consulta de CDR probada en producción con un comprobante real
- [ ] Resumen diario en producción con boletas ya enviadas una por una: confirmar que SUNAT lo acepta igual que beta

### Tributario y legal

- [ ] RUC del negocio piloto, inscrito como emisor electrónico con sistema propio
- [ ] Certificado digital válido para producción, cargado en MINAT
- [ ] Usuario secundario de Clave SOL con permisos de emisión, cargado en MINAT (cifrado)
- [ ] Respuesta escrita sobre si MINAT actúa como PSE (`PLAN_COMERCIALIZACION.md`)
- [ ] Contrato y términos del piloto firmados

### Operación

- [ ] El negocio tiene un procedimiento de contingencia escrito: qué hace la cajera si no hay internet (sigue cobrando; MINAT reintenta) y si la PC no prende
- [ ] Contacto de soporte y horario acordados
- [ ] Plan de reversión: cómo volver a la versión anterior (la anterior queda en GitHub Releases)
- [ ] Autorización expresa tuya para habilitar producción en esa instalación

## Antes de publicar cada versión

1. `python -m pytest`: cero fallas. Una prueba que falla no se marca como omitida para publicar.
2. `python -m ruff check app tests scripts`: limpio.
3. `python -m scripts.congelar_dependencias` y revisar el diff de `requirements-lock.txt`.
4. Auditoría de dependencias (`pip-audit -r requirements-lock.txt`) sin avisos nuevos en paquetes de producción.
5. Si cambió algo del XML, la firma o el resumen: `SUNAT_ENABLE_LIVE_TESTS=true python -m scripts.pruebas_beta` con los cuatro casos aceptados.
6. Si cambió el esquema: una migración nueva, `tests/test_migraciones.py` pasando, y respaldo de la base antes de aplicarla en cualquier local.
7. Subir la versión en `pyproject.toml`, `app/core/config.py` y `despliegue/minat_instalador.iss` (`tests/test_version_visible.py` lo vigila).
8. Si se tocó un `.js` o `.css` de la caja, subir su `?v=` para que el local no se quede con el anterior.
9. Publicar con `python -m scripts.publicar_en_github` y probar la actualización en una instalación de prueba antes que en un local.
