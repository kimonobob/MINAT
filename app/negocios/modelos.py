"""Los negocios que emiten a través de MINAT, y su numeración.

Un "negocio" es el inquilino: el negocio, la bodega, la pollería. Cada uno
tiene su RUC, su certificado y sus series. Todo lo que MINAT emite pertenece
a un negocio y nunca se cruza con otro.

El segmento (restaurante, bodega, …) es **configuración, no código**: MINAT
Restaurantes y MINAT Bodega son el mismo sistema con distinto perfil. Si
alguna vez hay que bifurcar el código por segmento, algo se hizo mal.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import date, datetime
from decimal import Decimal
from enum import Enum

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.core.secretos import cifrar, descifrar
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.tiempo import ahora_peru_naive

PREFIJO_LLAVE = "minat_"
CORRELATIVO_MAXIMO = 99_999_999

# La tasa general del IGV: 16% de IGV más 2% de IPM, que en el comprobante
# viajan juntos como un solo porcentaje.
TASA_IGV_GENERAL = Decimal("18.00")


class Segmento(str, Enum):
    """Vertical del negocio. Define el perfil, nunca una rama del código."""

    RESTAURANTE = "restaurante"
    BODEGA = "bodega"
    TIENDA = "tienda"
    SERVICIOS = "servicios"


def generar_llave() -> str:
    """Llave de acceso que se le entrega al negocio. Se muestra una sola vez."""
    return f"{PREFIJO_LLAVE}{secrets.token_hex(24)}"


def huella(llave: str) -> str:
    """Huella SHA-256 de la llave.

    En la base se guarda solo la huella: si alguien lee la tabla, no obtiene
    llaves utilizables.
    """
    return hashlib.sha256(llave.encode("utf-8")).hexdigest()


class Negocio(Base):
    """Un inquilino de MINAT."""

    __tablename__ = "negocios"

    id: Mapped[int] = mapped_column(primary_key=True)
    ruc: Mapped[str] = mapped_column(String(11), unique=True, index=True)
    razon_social: Mapped[str] = mapped_column(String(1500))
    nombre_comercial: Mapped[str | None] = mapped_column(String(1500), default=None)
    segmento: Mapped[str] = mapped_column(String(20), default=Segmento.RESTAURANTE.value)

    direccion: Mapped[str] = mapped_column(String(500))
    ubigeo: Mapped[str] = mapped_column(String(6))
    departamento: Mapped[str] = mapped_column(String(100))
    provincia: Mapped[str] = mapped_column(String(100))
    distrito: Mapped[str] = mapped_column(String(100))
    codigo_establecimiento: Mapped[str] = mapped_column(String(4), default="0000")

    # Tasa de IGV con la que emite este negocio.
    #
    # Es del negocio y no del código porque la tasa la determina el régimen
    # del contribuyente, no MINAT: la general es 18%, pero una MYPE acogida
    # a una tasa especial emite a la suya. Cambiarla es un acto
    # administrativo —del operador, con respaldo del contador—, así que vive
    # detrás del panel maestro y no de la llave del negocio.
    #
    # Un ítem puede traer su propia tasa y entonces manda el ítem: en una
    # misma carta puede haber platos a una tasa y otra cosa a la general.
    tasa_igv: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=TASA_IGV_GENERAL)

    # Una tasa que empieza a regir sola en una fecha. La de restaurantes
    # MYPE cambia por ley el 1 de enero (10.5% en 2026, 15% en 2027): sin
    # esto alguien tenía que cambiarla a medianoche (auditoría, AUD-04).
    tasa_igv_programada: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), default=None)
    tasa_igv_desde: Mapped[date | None] = mapped_column(Date, default=None)

    def tasa_igv_en(self, dia: date) -> Decimal:
        """La tasa que rige ese día: la programada desde su fecha, si hay."""
        desde = self.tasa_igv_desde
        if self.tasa_igv_programada is not None and desde is not None and dia >= desde:
            return self.tasa_igv_programada
        return self.tasa_igv

    # Huella de la llave de acceso; se compara contra esto al autenticar.
    llave_huella: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # La llave en claro, CIFRADA en reposo (ver `app/core/secretos.py`). No
    # es para autenticar -eso lo hace la huella- sino para que MINAT pueda
    # entregarle al dueño su caja "ya conectada" sin que la pegue a mano.
    # Sin llave maestra queda en claro, igual que las demás credenciales.
    llave_cifrada: Mapped[str | None] = mapped_column("llave", String(500), default=None)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)

    # Qué paquete de interfaz tiene enlazado este negocio (el sistema que el
    # equipo de MINAT diseñó para él: "restaurante", etc.). Nulo = ninguno
    # asignado todavía; el catálogo vive en `app/negocios/interfaces.py`.
    interfaz: Mapped[str | None] = mapped_column(String(40), default=None)

    # La licencia (suscripción) del negocio: el código firmado que pegó, y la
    # fecha hasta la que vale, ya extraída y verificada. Nula = sin licencia.
    # La verificación vive en `app/core/licencia.py`; acá solo se guarda el
    # resultado para decidir rápido si puede emitir.
    licencia_token: Mapped[str | None] = mapped_column(String(600), default=None)
    licencia_hasta: Mapped[date | None] = mapped_column(Date, default=None)

    # Rutas y credenciales propias de este negocio. El certificado nunca se
    # comparte entre inquilinos.
    #
    # Las dos contraseñas se guardan CIFRADAS cuando hay llave maestra
    # configurada (ver `app/core/secretos.py`). Las columnas se leen y se
    # escriben a través de las propiedades de abajo, no directamente: quien
    # lea la columna cruda obtiene el texto cifrado, que es justo lo que se
    # busca si alguien se lleva un respaldo.
    certificado_ruta: Mapped[str | None] = mapped_column(String(500), default=None)
    certificado_password_cifrada: Mapped[str | None] = mapped_column(
        "certificado_password", String(500), default=None
    )
    sunat_usuario: Mapped[str | None] = mapped_column(String(100), default=None)
    sunat_password_cifrada: Mapped[str | None] = mapped_column(
        "sunat_password", String(500), default=None
    )

    @property
    def certificado_password(self) -> str | None:
        return descifrar(self.certificado_password_cifrada)

    @certificado_password.setter
    def certificado_password(self, valor: str | None) -> None:
        self.certificado_password_cifrada = cifrar(valor)

    @property
    def sunat_password(self) -> str | None:
        return descifrar(self.sunat_password_cifrada)

    @sunat_password.setter
    def sunat_password(self, valor: str | None) -> None:
        self.sunat_password_cifrada = cifrar(valor)

    @property
    def llave(self) -> str | None:
        """La llave de acceso en claro, descifrada. None si no se guardó."""
        return descifrar(self.llave_cifrada)

    @llave.setter
    def llave(self, valor: str | None) -> None:
        self.llave_cifrada = cifrar(valor)

    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)

    series: Mapped[list[Serie]] = relationship(
        back_populates="negocio", cascade="all, delete-orphan"
    )

    def como_emisor(self) -> EmpresaEmisora:
        """El emisor del comprobante sale de aquí, nunca de la petición."""
        return EmpresaEmisora(
            ruc=self.ruc,
            razon_social=self.razon_social,
            nombre_comercial=self.nombre_comercial,
            direccion=self.direccion,
            ubigeo=self.ubigeo,
            departamento=self.departamento,
            provincia=self.provincia,
            distrito=self.distrito,
        )

    def establecimiento_principal(self) -> Establecimiento:
        return Establecimiento(
            codigo=self.codigo_establecimiento,
            nombre=self.nombre_comercial or self.razon_social,
            direccion=self.direccion,
            ubigeo=self.ubigeo,
            departamento=self.departamento,
            provincia=self.provincia,
            distrito=self.distrito,
        )


class Serie(Base):
    """Correlativo de una serie, por negocio.

    Aquí vive el número que SUNAT no perdona repetir. `ultimo_numero` guarda
    el último entregado; el siguiente se reserva con un UPDATE atómico (ver
    `servicio.reservar_correlativo`).
    """

    __tablename__ = "series"
    __table_args__ = (UniqueConstraint("negocio_id", "tipo", "serie", name="uq_serie_por_negocio"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    tipo: Mapped[str] = mapped_column(String(2))
    serie: Mapped[str] = mapped_column(String(4))
    ultimo_numero: Mapped[int] = mapped_column(Integer, default=0)

    negocio: Mapped[Negocio] = relationship(back_populates="series")


__all__ = [
    "CORRELATIVO_MAXIMO",
    "PREFIJO_LLAVE",
    "TASA_IGV_GENERAL",
    "Negocio",
    "Segmento",
    "Serie",
    "generar_llave",
    "huella",
]
