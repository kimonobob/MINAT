from pydantic import BaseModel, Field, model_validator

from app.tributacion.domain.documentos import validar_documento_identidad
from app.tributacion.domain.enums import TipoDocumentoIdentidad


class Cliente(BaseModel):
    """Adquirente del comprobante.

    La validación del número depende del tipo de documento:
    DNI exige 8 dígitos y RUC exige 11 dígitos numéricos.
    """

    tipo_documento: TipoDocumentoIdentidad
    numero_documento: str
    nombre_razon_social: str = Field(min_length=1)
    direccion: str | None = None
    email: str | None = None

    @model_validator(mode="after")
    def _validar_documento(self) -> "Cliente":
        self.numero_documento = validar_documento_identidad(
            self.tipo_documento, self.numero_documento
        )
        return self
