"""Las instalaciones que reportan al central, y lo último que dijo cada una."""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta

from sqlalchemy import Boolean, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.tributacion.domain.tiempo import ahora_peru_naive

PREFIJO_LLAVE = "minat_inst_"

# Cuánto puede callar una instalación antes de darla por perdida. Con un
# reporte cada 10 minutos, media hora son tres reportes seguidos sin llegar:
# ya no es un reinicio del router, es que esa máquina no está.
MINUTOS_PARA_DARLA_POR_CAIDA = 30


def generar_llave() -> str:
    """Llave de la instalación. Se entrega una vez y se pone en su .env."""
    return f"{PREFIJO_LLAVE}{secrets.token_hex(24)}"


def huella(llave: str) -> str:
    return hashlib.sha256(llave.encode("utf-8")).hexdigest()


class Instalacion(Base):
    """Un MINAT corriendo en el local de un cliente.

    No guarda nada del negocio salvo cómo identificarlo y su último parte.
    Los comprobantes viven allá; acá solo está la foto de cómo iba.
    """

    __tablename__ = "instalaciones"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Cómo la llama el operador: "Chifa Cuatro Dragones - Jr. Lima".
    nombre: Mapped[str] = mapped_column(String(200))
    # RUC esperado. Sirve para notar si una instalación empieza a reportar
    # un negocio distinto del que se le dio de alta.
    ruc: Mapped[str] = mapped_column(String(11), index=True)

    llave_huella: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    activa: Mapped[bool] = mapped_column(Boolean, default=True)

    creada_en: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive)
    ultimo_reporte: Mapped[datetime | None] = mapped_column(DateTime, default=None, index=True)
    reportes: Mapped[int] = mapped_column(Integer, default=0)

    # Lo que dijo la última vez, tal como llegó. En JSON y no en columnas
    # porque el parte va a crecer —hoy son alertas y certificado, mañana
    # espacio en disco— y cada campo nuevo no debería costar una migración.
    parte_json: Mapped[str] = mapped_column(Text, default="{}")

    @property
    def parte(self) -> dict:
        try:
            return json.loads(self.parte_json or "{}")
        except json.JSONDecodeError:  # pragma: no cover - texto corrupto en disco
            return {}

    def callada_desde(self, ahora: datetime | None = None) -> int | None:
        """Minutos sin reportar. None si nunca reportó."""
        if self.ultimo_reporte is None:
            return None
        momento = ahora or ahora_peru_naive()
        return int((momento - self.ultimo_reporte).total_seconds() // 60)

    def en_linea(self, ahora: datetime | None = None) -> bool:
        callada = self.callada_desde(ahora)
        return callada is not None and callada < MINUTOS_PARA_DARLA_POR_CAIDA

    def como_dict(self, ahora: datetime | None = None) -> dict:
        parte = self.parte
        return {
            "id": self.id,
            "nombre": self.nombre,
            "ruc": self.ruc,
            "activa": self.activa,
            "en_linea": self.en_linea(ahora),
            "callada_hace_minutos": self.callada_desde(ahora),
            "ultimo_reporte": self.ultimo_reporte.isoformat() if self.ultimo_reporte else None,
            "reportes": self.reportes,
            "alta": self.creada_en.date().isoformat(),
            **parte,
        }


def limite_de_silencio(ahora: datetime | None = None) -> datetime:
    return (ahora or ahora_peru_naive()) - timedelta(minutes=MINUTOS_PARA_DARLA_POR_CAIDA)


__all__ = [
    "MINUTOS_PARA_DARLA_POR_CAIDA",
    "PREFIJO_LLAVE",
    "Instalacion",
    "generar_llave",
    "huella",
    "limite_de_silencio",
]
