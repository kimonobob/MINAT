from pydantic import BaseModel, ConfigDict, Field

from app.tributacion.domain.enums import TipoAfectacionIGV, UnidadMedida
from app.tributacion.domain.money import ImporteDecimal


class Producto(BaseModel):
    """Catálogo de productos/servicios del contribuyente.

    El código de producto SUNAT/UNSPSC es opcional: no bloquea la creación
    del producto ni la emisión de comprobantes.
    """

    # Un campo desconocido es casi siempre un error del emisor (nombre mal
    # escrito, dato que se cree aplicado y se ignora). En software de dinero
    # eso debe fallar, no pasar en silencio.
    model_config = ConfigDict(extra="forbid")

    codigo: str = Field(min_length=1, max_length=30)
    descripcion: str = Field(min_length=1, max_length=250)
    unidad_medida: UnidadMedida
    precio_unitario: ImporteDecimal = Field(gt=0)
    afectacion_igv: TipoAfectacionIGV
    codigo_sunat: str | None = None
    codigo_barras: str | None = None
