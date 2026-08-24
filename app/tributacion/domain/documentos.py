from app.tributacion.domain.enums import TipoComprobante, TipoDocumentoIdentidad

_LONGITUDES_DOCUMENTO = {
    TipoDocumentoIdentidad.DNI: 8,
    TipoDocumentoIdentidad.RUC: 11,
}

_PREFIJOS_SERIE = {
    TipoComprobante.FACTURA: "F",
    TipoComprobante.BOLETA: "B",
}


def validar_documento_identidad(tipo: TipoDocumentoIdentidad, numero: str) -> str:
    """Valida formato/longitud del documento según catálogo 06.

    Solo validación estructural; la verificación contra RENIEC/SUNAT se
    evaluará en un hito posterior.
    """
    numero_limpio = (numero or "").strip()
    if not numero_limpio:
        raise ValueError("El número de documento es obligatorio")
    longitud = _LONGITUDES_DOCUMENTO.get(tipo)
    if longitud is not None and (len(numero_limpio) != longitud or not numero_limpio.isdigit()):
        nombre = tipo.name.replace("_", " ")
        raise ValueError(
            f"{nombre} debe tener exactamente {longitud} dígitos numéricos, se recibió '{numero}'"
        )
    return numero_limpio


def validar_serie_comprobante(tipo: TipoComprobante, serie: str) -> str:
    """Valida serie electrónica: F### para factura, B### para boleta."""
    prefijo = _PREFIJOS_SERIE.get(tipo)
    if prefijo is None:
        raise ValueError(f"El tipo de comprobante {tipo.value} no tiene serie definida")
    serie_normalizada = (serie or "").strip().upper()
    if (
        len(serie_normalizada) != 4
        or not serie_normalizada.startswith(prefijo)
        or not serie_normalizada[1:].isdigit()
    ):
        raise ValueError(
            f"Serie inválida para {tipo.name}: debe tener 4 caracteres con formato "
            f"{prefijo}### (ejemplo {prefijo}001)"
        )
    return serie_normalizada


def validar_cliente_para_comprobante(
    tipo: TipoComprobante, tipo_documento_cliente: TipoDocumentoIdentidad
) -> None:
    """Regla básica: la factura exige cliente con RUC.

    La boleta admite cualquier documento soportado, incluido el cliente
    genérico (código 0).

    Pendiente para un hito tributario posterior: reglas de identificación
    obligatoria según importe y casos excepcionales.
    """
    if tipo == TipoComprobante.FACTURA and tipo_documento_cliente != TipoDocumentoIdentidad.RUC:
        raise ValueError("Una Factura electrónica requiere un cliente con RUC")
