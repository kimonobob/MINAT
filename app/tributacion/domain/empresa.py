from pydantic import BaseModel, Field, field_validator

from app.tributacion.domain.documentos import validar_documento_identidad
from app.tributacion.domain.enums import TipoDocumentoIdentidad


def validar_ubigeo(valor: str) -> str:
    if len(valor) != 6 or not valor.isdigit():
        raise ValueError("El ubigeo debe tener exactamente 6 dígitos numéricos")
    return valor


class EmpresaEmisora(BaseModel):
    """Contribuyente emisor de comprobantes."""

    ruc: str
    razon_social: str = Field(min_length=1)
    nombre_comercial: str | None = None
    direccion: str = Field(min_length=1)
    ubigeo: str
    departamento: str = Field(min_length=1)
    provincia: str = Field(min_length=1)
    distrito: str = Field(min_length=1)
    codigo_pais: str = "PE"

    @field_validator("ruc")
    @classmethod
    def _validar_formato_ruc(cls, valor: str) -> str:
        return validar_documento_identidad(TipoDocumentoIdentidad.RUC, valor)

    @field_validator("ubigeo")
    @classmethod
    def _validar_formato_ubigeo(cls, valor: str) -> str:
        return validar_ubigeo(valor)


class Establecimiento(BaseModel):
    """Local o sucursal del emisor (una empresa puede tener N establecimientos)."""

    codigo: str = Field(min_length=1)
    nombre: str = Field(min_length=1)
    direccion: str = Field(min_length=1)
    ubigeo: str
    departamento: str = Field(min_length=1)
    provincia: str = Field(min_length=1)
    distrito: str = Field(min_length=1)

    @field_validator("ubigeo")
    @classmethod
    def _validar_formato_ubigeo(cls, valor: str) -> str:
        return validar_ubigeo(valor)
