"""Los negocios que emiten a través de MINAT, y su numeración.

Un "negocio" es el inquilino: el chifa, la bodega, la pollería. Cada uno
tiene su RUC, su certificado y sus series. Todo lo que MINAT emite pertenece
a un negocio y nunca se cruza con otro.

El segmento (restaurante, bodega, …) es **configuración, no código**: MINAT
Restaurantes y MINAT Bodega son el mismo sistema con distinto perfil. Si
alguna vez hay que bifurcar el código por segmento, algo se hizo mal.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime
from enum import Enum

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.tributacion.domain.empresa import EmpresaEmisora, Establecimiento
from app.tributacion.domain.tiempo import ahora_peru

PREFIJO_LLAVE = "minat_"
CORRELATIVO_MAXIMO = 99_999_999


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

    # Huella de la llave de acceso; la llave en claro no se guarda nunca.
    llave_huella: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    activo: Mapped[bool] = mapped_column(Boolean, default=True)

    # Rutas y credenciales propias de este negocio. El certificado nunca se
    # comparte entre inquilinos.
    certificado_ruta: Mapped[str | None] = mapped_column(String(500), default=None)
    certificado_password: Mapped[str | None] = mapped_column(String(200), default=None)
    sunat_usuario: Mapped[str | None] = mapped_column(String(100), default=None)
    sunat_password: Mapped[str | None] = mapped_column(String(200), default=None)

    creado_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru)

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
    "Negocio",
    "Segmento",
    "Serie",
    "generar_llave",
    "huella",
]
