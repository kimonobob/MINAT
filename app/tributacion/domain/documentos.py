from decimal import Decimal

from app.tributacion.domain.enums import TipoComprobante, TipoDocumentoIdentidad

_LONGITUDES_DOCUMENTO = {
    TipoDocumentoIdentidad.DNI: 8,
    TipoDocumentoIdentidad.RUC: 11,
}

_PREFIJOS_SERIE = {
    TipoComprobante.FACTURA: "F",
    TipoComprobante.BOLETA: "B",
}

# La nota de crédito no tiene prefijo propio: hereda el del documento que
# corrige. Una nota sobre una boleta va en serie B, sobre una factura en F.
# Por eso acá se admiten los dos, y la coherencia con el documento afectado
# se valida aparte, en `validar_serie_de_nota`.
_PREFIJOS_NOTA = ("B", "F")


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


def validar_tasa_unica(items) -> None:
    """Un comprobante, una tasa de IGV.

    SUNAT lo rechaza con el código **3462**: "La tasa del IGV debe ser la
    misma en todas las líneas o ítems del documento". No es una
    interpretación nuestra; es lo que contesta el servicio.

    Se valida acá y no después porque un rechazo cuesta caro: el
    correlativo ya se gastó y queda un comprobante rechazado en el
    registro. Mejor negarse antes de emitir.

    Si el negocio vende a dos tasas —platos a la especial y otra cosa a la
    general— tienen que ir en **dos comprobantes distintos**.
    """
    tasas = {f"{item.tasa_igv:.2f}" for item in items}
    if len(tasas) > 1:
        raise ValueError(
            "Un comprobante no puede mezclar tasas de IGV: se encontraron "
            + ", ".join(f"{t}%" for t in sorted(tasas))
            + ". SUNAT lo rechaza (código 3462). Emite un comprobante por cada tasa."
        )


def validar_serie_de_nota(serie: str, tipo_afectado: TipoComprobante) -> str:
    """La serie de una nota de crédito tiene que ser del mismo tipo que corrige.

    Una nota en serie F sobre una boleta es un documento incoherente: SUNAT
    la rechaza, y con razón. El prefijo lo manda el documento afectado.
    """
    normalizada = _serie_con_prefijo(serie, _PREFIJOS_NOTA, "NOTA_CREDITO")
    esperado = _PREFIJOS_SERIE[tipo_afectado]
    if normalizada[0] != esperado:
        raise ValueError(
            f"La nota de crédito de {tipo_afectado.name.lower()} {serie} debe ir en una serie "
            f"{esperado}###, no {normalizada}: la serie de la nota sigue al documento que corrige"
        )
    return normalizada


def _serie_con_prefijo(serie: str, prefijos: tuple[str, ...], nombre: str) -> str:
    normalizada = (serie or "").strip().upper()
    if len(normalizada) != 4 or normalizada[0] not in prefijos or not normalizada[1:].isdigit():
        opciones = " o ".join(f"{p}###" for p in prefijos)
        raise ValueError(
            f"Serie inválida para {nombre}: debe tener 4 caracteres con formato "
            f"{opciones}, se recibió '{serie}'"
        )
    return normalizada


def validar_serie_comprobante(tipo: TipoComprobante, serie: str) -> str:
    """Valida serie electrónica: F### para factura, B### para boleta."""
    if tipo == TipoComprobante.NOTA_CREDITO:
        # Sin saber a qué documento corrige solo se puede exigir la forma.
        return _serie_con_prefijo(serie, _PREFIJOS_NOTA, "NOTA_CREDITO")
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


# RS 303-2018/SUNAT: la boleta lleva tipo y número de documento del
# adquirente "cuando el importe total por boleta de venta electrónica supere
# la suma de setecientos soles (S/ 700.00)".
TOPE_BOLETA_SIN_DOCUMENTO = Decimal("700.00")


def validar_identificacion_por_importe(
    tipo: TipoComprobante,
    tipo_documento_cliente: TipoDocumentoIdentidad,
    importe_total: Decimal,
    moneda: str = "PEN",
) -> None:
    """Una boleta de más de S/ 700 no puede ir a nombre del cliente genérico.

    Solo se compara en soles: en otra moneda el tope depende del tipo de
    cambio del día, que el motor no tiene.
    """
    if (
        tipo == TipoComprobante.BOLETA
        and moneda == "PEN"
        and importe_total > TOPE_BOLETA_SIN_DOCUMENTO
        and tipo_documento_cliente == TipoDocumentoIdentidad.NO_DOMICILIADO_SIN_RUC
    ):
        raise ValueError(
            f"Una boleta de más de S/ {TOPE_BOLETA_SIN_DOCUMENTO} necesita el DNI (u otro "
            f"documento) del cliente: este total es S/ {importe_total}."
        )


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
