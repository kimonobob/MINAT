"""La nota de crédito: cómo se corrige algo que SUNAT ya aceptó.

Un comprobante electrónico aceptado **no se borra y no se edita**. Si el
mozo marcó el plato equivocado, si el cliente devolvió algo o si se cobró de
más, lo que corresponde es emitir otro documento —la nota de crédito— que
apunte al primero y diga qué le pasó.

Eso tiene dos consecuencias que conviene tener presentes al leer esto:

1. La nota **referencia** al documento afectado. No lo modifica: el original
   sigue existiendo, aceptado, con su XML y su constancia intactos.
2. La nota tiene **su propia numeración**, en una serie del mismo tipo que
   el documento que corrige. Una nota sobre una boleta va en serie B; sobre
   una factura, en F.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.tributacion.domain.enums import TipoComprobante, TipoNotaCredito

CORRELATIVO_MAXIMO = 99_999_999


class DocumentoAfectado(BaseModel):
    """El comprobante que la nota corrige."""

    model_config = ConfigDict(extra="forbid")

    tipo: TipoComprobante
    serie: str
    numero: int = Field(ge=1, le=CORRELATIVO_MAXIMO)

    @field_validator("tipo")
    @classmethod
    def _no_se_corrige_una_nota(cls, valor: TipoComprobante) -> TipoComprobante:
        """Una nota de crédito sobre otra nota de crédito no existe."""
        if valor == TipoComprobante.NOTA_CREDITO:
            raise ValueError(
                "Una nota de crédito solo puede corregir una factura o una boleta, "
                "no otra nota de crédito"
            )
        return valor

    @property
    def numeracion(self) -> str:
        return f"{self.serie.upper()}-{self.numero:08d}"

    @property
    def numeracion_con_tipo(self) -> str:
        """Con el tipo delante: una boleta B001-1 y una factura F001-1 conviven."""
        return f"{self.tipo.value}-{self.numeracion}"


class NotaCredito(BaseModel):
    """Los datos propios de la nota: a qué apunta y por qué."""

    model_config = ConfigDict(extra="forbid")

    tipo_nota: TipoNotaCredito
    # El sustento va impreso y viaja en el XML. SUNAT lo exige (cbc:Description
    # de cac:DiscrepancyResponse) y es lo único que explica, meses después,
    # por qué se anuló esa venta.
    motivo: str = Field(min_length=3, max_length=250)
    afectado: DocumentoAfectado


__all__ = ["CORRELATIVO_MAXIMO", "DocumentoAfectado", "NotaCredito"]
