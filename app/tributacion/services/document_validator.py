from app.tributacion.domain.comprobante import Comprobante
from app.tributacion.domain.documentos import (
    validar_cliente_para_comprobante,
    validar_serie_comprobante,
    validar_tasa_unica,
)


class DocumentValidator:
    """Validaciones de coherencia del documento antes de calcular o emitir.

    Punto único de extensión para reglas avanzadas futuras: identificación
    obligatoria del cliente según importe, tasas especiales por régimen,
    reglas completas de exportación, etc. Hoy delega en las reglas básicas
    del dominio (serie/tipo y tipo de comprobante/documento del cliente).
    """

    def validar(self, comprobante: Comprobante) -> None:
        validar_serie_comprobante(comprobante.tipo, comprobante.serie)
        validar_cliente_para_comprobante(comprobante.tipo, comprobante.cliente.tipo_documento)
        validar_tasa_unica(comprobante.items)
