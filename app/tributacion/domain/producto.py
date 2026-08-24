from decimal import Decimal

from pydantic import BaseModel, Field

from app.tributacion.domain.enums import TipoAfectacionIGV, UnidadMedida
from app.tributacion.domain.money import ImporteDecimal


class Producto(BaseModel):
    """Catálogo de productos/servicios del contribuyente.

    El código de producto SUNAT/UNSPSC es opcional: no bloquea la creación
    del producto ni la emisión de comprobantes.
    """

    codigo: str = Field(min_length=1)
    descripcion: str = Field(min_length=1)
    unidad_medida: UnidadMedida
    precio_unitario: ImporteDecimal = Field(gt=0)
    afectacion_igv: TipoAfectacionIGV
    codigo_sunat: str | None = None
    codigo_barras: str | None = None
