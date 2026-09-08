from datetime import date, time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.tributacion.domain.cliente import Cliente
from app.tributacion.domain.documentos import (
    validar_cliente_para_comprobante,
    validar_serie_comprobante,
    validar_serie_de_nota,
)
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.enums import (
    FormaPago,
    Moneda,
    TipoComprobante,
    TipoOperacion,
)
from app.tributacion.domain.item import ComprobanteItem, ItemCalculado
from app.tributacion.domain.money import ImporteDecimal
from app.tributacion.domain.nota import NotaCredito
from app.tributacion.domain.tiempo import fecha_emision_peru, hora_emision_peru
from app.tributacion.domain.totales import ComprobanteTotales

CORRELATIVO_MAXIMO = 99_999_999

# Tope de líneas por comprobante.
#
# No sale de una regla de SUNAT sino del sentido común y de la defensa: un
# comprobante con mil líneas no existe en un restaurante, y sin tope una
# sola petición puede hacer que el servidor calcule y arme un XML enorme.
# En un servidor que atiende a varios negocios, eso lo paga todo el mundo.
MAXIMO_ITEMS = 500


class Comprobante(BaseModel):
    """Comprobante interno previo a la emisión.

    No existe ningún campo de totales de entrada: los totales los produce
    exclusivamente TaxCalculator y jamás se aceptan desde el exterior.
    """

    # Un campo desconocido es casi siempre un error del emisor (nombre mal
    # escrito, dato que se cree aplicado y se ignora). En software de dinero
    # eso debe fallar, no pasar en silencio.
    model_config = ConfigDict(extra="forbid")

    tipo: TipoComprobante
    serie: str
    # SUNAT admite un correlativo de hasta 8 dígitos por serie.
    numero: int = Field(ge=1, le=CORRELATIVO_MAXIMO)
    # Siempre en hora peruana: el reloj del servidor puede estar en UTC.
    fecha_emision: date = Field(default_factory=fecha_emision_peru)
    hora_emision: time = Field(default_factory=hora_emision_peru)
    moneda: Moneda = Moneda.PEN
    # Tipo de cambio venta del día de la emisión, obligatorio si la moneda no
    # es el sol y prohibido si lo es.
    #
    # No es un adorno: en una factura en dólares SUNAT necesita saber a
    # cuánto se convirtió, porque el IGV y la renta se determinan en soles.
    # Un comprobante en dólares sin tipo de cambio dice cuánto se cobró pero
    # no cuánto se tributó.
    tipo_cambio: ImporteDecimal | None = Field(default=None, gt=0)
    # cbc:ProfileID en el XML UBL 2.1 (catálogo 51).
    tipo_operacion: TipoOperacion = TipoOperacion.VENTA_INTERNA
    # cac:PaymentTerms; obligatoria en facturas (RS 193-2020).
    forma_pago: FormaPago = FormaPago.CONTADO
    emisor: EmpresaEmisora
    establecimiento: Establecimiento
    cliente: Cliente
    items: list[ComprobanteItem] = Field(min_length=1, max_length=MAXIMO_ITEMS)
    observaciones: str | None = None

    # Solo en las notas de crédito: a qué documento apuntan y por qué. En una
    # factura o una boleta este campo sobra y se rechaza, porque un
    # comprobante que dice corregir algo sin ser una nota es un error.
    nota: NotaCredito | None = None

    @model_validator(mode="after")
    def _validar_moneda(self) -> "Comprobante":
        """Que la moneda y el tipo de cambio digan lo mismo.

        Dos errores distintos y los dos silenciosos si no se comprueban acá:
        una factura en dólares sin tipo de cambio se emite con el importe en
        soles mal declarado, y un tipo de cambio en una venta en soles
        significa que quien la armó creyó estar facturando en otra moneda.
        """
        if self.moneda is Moneda.PEN:
            if self.tipo_cambio is not None:
                raise ValueError(
                    "Una venta en soles no lleva tipo de cambio: no hay nada que convertir"
                )
        elif self.tipo_cambio is None:
            raise ValueError(
                f"Un comprobante en {self.moneda.value} necesita el tipo de cambio del "
                "día: sin él SUNAT no puede saber cuánto se tributó en soles"
            )

        # Una boleta en moneda extranjera se emite sin problema y después no
        # se puede informar: el resumen diario se expresa en soles. Antes de
        # dejar al negocio con una boleta que no puede declarar, se dice acá
        # —para dólares existe la factura, que se envía una por una.
        if self.tipo is TipoComprobante.BOLETA and self.moneda is not Moneda.PEN:
            raise ValueError(
                "Las boletas se emiten en soles porque el resumen diario se informa en "
                f"soles. Para cobrar en {self.moneda.value}, emite factura"
            )
        return self

    @model_validator(mode="after")
    def _validar_documento(self) -> "Comprobante":
        if self.tipo == TipoComprobante.NOTA_CREDITO:
            if self.nota is None:
                raise ValueError(
                    "Una nota de crédito necesita decir qué documento corrige y por qué"
                )
            self.serie = validar_serie_de_nota(self.serie, self.nota.afectado.tipo)
            # El cliente de la nota es el del documento original, así que la
            # regla del RUC se aplica sobre el tipo de aquel: una nota sobre
            # factura exige RUC, sobre boleta no.
            validar_cliente_para_comprobante(self.nota.afectado.tipo, self.cliente.tipo_documento)
        else:
            if self.nota is not None:
                raise ValueError(
                    f"Un comprobante de tipo {self.tipo.value} no puede llevar datos de "
                    "nota de crédito: eso solo corresponde al tipo 07"
                )
            self.serie = validar_serie_comprobante(self.tipo, self.serie)
            validar_cliente_para_comprobante(self.tipo, self.cliente.tipo_documento)
        return self

    @property
    def es_nota_credito(self) -> bool:
        return self.tipo == TipoComprobante.NOTA_CREDITO


class ComprobanteCalculado(BaseModel):
    """Resultado del motor tributario: comprobante + ítems + totales calculados."""

    comprobante: Comprobante
    items: list[ItemCalculado]
    totales: ComprobanteTotales
