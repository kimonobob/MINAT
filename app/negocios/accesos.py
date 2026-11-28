"""Quién tocó los datos de cada negocio, y qué hizo.

Mientras MINAT corría en la máquina del local, esto no tenía sentido: el
dueño era el único que entraba a su propia computadora. Alojando los datos
de varios contribuyentes en un servidor, la pregunta cambia — y no es
"¿alguien entró?" sino **"¿quién miró lo mío y cuándo?"**, que es la que un
cliente tiene derecho a hacer y tú tienes que poder responder.

Qué se anota y qué no:

- Se anota lo que hace **el operador** sobre un negocio: abrir su ficha,
  cambiarle la tasa de IGV, rotarle la llave. Es acceso de soporte a datos
  ajenos y es exactamente lo que hay que poder mostrar.
- **No** se anota lo que hace el negocio con lo suyo. Que un restaurante emita
  sus boletas no es un acceso: es su trabajo, y ya queda registrado en sus
  comprobantes.
- **Nunca** se anota el contenido. Ni llaves, ni contraseñas, ni datos de
  los clientes del local. Un registro de accesos es un archivo más que se
  copia y se manda; si guarda secretos, los multiplica.

El registro es **de solo escritura** desde el código: se agrega, no se
edita ni se borra. Un historial que se puede corregir no sirve para lo que
existe.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, ForeignKey, String, desc, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.core.database import Base
from app.negocios.modelos import Negocio
from app.tributacion.domain.tiempo import ahora_peru_naive


class Accion(str, Enum):
    """Lo que se puede hacer sobre un negocio desde fuera de él."""

    ALTA = "alta"
    VER_FICHA = "ver_ficha"
    VER_COMPROBANTES = "ver_comprobantes"
    CAMBIAR_TASA = "cambiar_tasa"
    ROTAR_LLAVE = "rotar_llave"
    ASIGNAR_INTERFAZ = "asignar_interfaz"
    VER_SECRETOS = "ver_secretos"
    RENOVAR_CERTIFICADO = "renovar_certificado"
    CARGAR_CLAVE_SOL = "cargar_clave_sol"
    CARGAR_LICENCIA = "cargar_licencia"
    DESACTIVAR = "desactivar"
    ACTIVAR = "activar"
    ENLAZAR_EQUIPO = "enlazar_equipo"
    QUITAR_EQUIPO = "quitar_equipo"


# Cómo se le explica cada acción a quien lee el registro: el dueño del
# local, no un programador.
EN_CASTELLANO = {
    Accion.ALTA: "Dio de alta el negocio",
    Accion.VER_FICHA: "Abrió la ficha del negocio",
    Accion.VER_COMPROBANTES: "Revisó los comprobantes emitidos",
    Accion.CAMBIAR_TASA: "Cambió la tasa de IGV",
    Accion.ROTAR_LLAVE: "Generó una llave de acceso nueva",
    Accion.ASIGNAR_INTERFAZ: "Cambió la interfaz asignada",
    Accion.VER_SECRETOS: "Mostró las credenciales del negocio",
    Accion.RENOVAR_CERTIFICADO: "Renovó el certificado digital",
    Accion.CARGAR_CLAVE_SOL: "Cargó o cambió la Clave SOL",
    Accion.CARGAR_LICENCIA: "Cargó una licencia (renovó la suscripción)",
    Accion.DESACTIVAR: "Desactivó el negocio",
    Accion.ACTIVAR: "Reactivó el negocio",
    Accion.ENLAZAR_EQUIPO: "Dio un código para enlazar un equipo del salón",
    Accion.QUITAR_EQUIPO: "Le quitó el permiso a un equipo del salón",
}


class Acceso(Base):
    """Una entrada del registro. Se agrega y no se toca más."""

    __tablename__ = "accesos"

    id: Mapped[int] = mapped_column(primary_key=True)
    negocio_id: Mapped[int] = mapped_column(ForeignKey("negocios.id"), index=True)
    cuando: Mapped[datetime] = mapped_column(DateTime, default=ahora_peru_naive, index=True)

    accion: Mapped[str] = mapped_column(String(30))
    # Desde dónde. Con un proxy delante esto es la IP del proxy si no está
    # configurado para pasar la original; se anota lo que se ve, sin
    # pretender que es la verdad absoluta.
    origen: Mapped[str | None] = mapped_column(String(60), default=None)
    # Una línea de contexto, en castellano y sin secretos: "18.00% -> 10.50%".
    detalle: Mapped[str | None] = mapped_column(String(300), default=None)

    def como_dict(self) -> dict:
        try:
            titulo = EN_CASTELLANO[Accion(self.accion)]
        except ValueError:  # pragma: no cover - acción de una versión futura
            titulo = self.accion
        return {
            "cuando": self.cuando.isoformat(),
            "accion": self.accion,
            "titulo": titulo,
            "detalle": self.detalle,
            "origen": self.origen,
        }


def anotar(
    sesion: Session,
    negocio: Negocio,
    accion: Accion,
    *,
    detalle: str | None = None,
    origen: str | None = None,
) -> Acceso:
    """Deja constancia de un acceso de soporte."""
    fila = Acceso(
        negocio_id=negocio.id,
        accion=accion.value,
        detalle=detalle[:300] if detalle else None,
        origen=origen[:60] if origen else None,
    )
    sesion.add(fila)
    sesion.commit()
    return fila


def accesos_de(sesion: Session, negocio: Negocio, limite: int = 50) -> list[Acceso]:
    """El historial de un negocio, del más reciente al más antiguo."""
    return list(
        sesion.scalars(
            select(Acceso)
            .where(Acceso.negocio_id == negocio.id)
            .order_by(desc(Acceso.cuando), desc(Acceso.id))
            .limit(limite)
        )
    )


__all__ = ["EN_CASTELLANO", "Acceso", "Accion", "accesos_de", "anotar"]
