from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tributacion.domain.documentos import validar_documento_identidad
from app.tributacion.domain.enums import TipoDocumentoIdentidad


class Cliente(BaseModel):
    """Adquirente del comprobante.

    La validación del número depende del tipo de documento:
    DNI exige 8 dígitos y RUC exige 11 dígitos numéricos.
    """

    # Un campo desconocido es casi siempre un error del emisor (nombre mal
    # escrito, dato que se cree aplicado y se ignora). En software de dinero
    # eso debe fallar, no pasar en silencio.
    model_config = ConfigDict(extra="forbid")

    tipo_documento: TipoDocumentoIdentidad
    numero_documento: str
    # SUNAT: cbc:RegistrationName es an..1500 y exige un MINIMO de 3
    # caracteres (ERROR 2022). Un nombre de una letra lo rechaza.
    nombre_razon_social: str = Field(min_length=3, max_length=1500)
    direccion: str | None = None
    email: str | None = None

    @model_validator(mode="after")
    def _validar_documento(self) -> "Cliente":
        self.numero_documento = validar_documento_identidad(
            self.tipo_documento, self.numero_documento
        )
        return self
