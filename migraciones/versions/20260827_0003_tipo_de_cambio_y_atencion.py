"""El tipo de cambio del día y lo que el operador anota sobre cada alerta.

Tres cosas, y ninguna toca datos existentes:

- `tipos_de_cambio`: lo publicado cada día. Se llena solo, consultando al
  proveedor una vez por fecha y nunca más — un tipo de cambio pasado no
  cambia.
- `atencion_alertas`: quién se ocupa de cada alerta y hasta cuándo se
  pospuso. Las alertas siguen siendo reglas que se recalculan; esto es lo
  que una persona anotó sobre ellas.
- `comprobantes.tipo_cambio`: a cuánto se convirtió esa factura. Nula en
  todo lo ya emitido, que estaba en soles y por definición no lo lleva.

Original:  tipo de cambio y atencion de alertas

Revision ID: 7f2b0c5ae441
Revises: 52a51f284993
Create Date: 2026-08-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7f2b0c5ae441"
down_revision: str | Sequence[str] | None = "52a51f284993"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tipos_de_cambio",
        sa.Column("fecha", sa.Date(), nullable=False),
        sa.Column("compra", sa.String(length=16), nullable=False),
        sa.Column("venta", sa.String(length=16), nullable=False),
        sa.Column("publicado_el", sa.Date(), nullable=False),
        sa.Column("obtenido_en", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("fecha"),
    )

    op.create_table(
        "atencion_alertas",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("negocio_id", sa.Integer(), nullable=False),
        sa.Column("clave", sa.String(length=120), nullable=False),
        sa.Column("asignado_a", sa.String(length=120), nullable=True),
        sa.Column("nota", sa.Text(), nullable=True),
        sa.Column("pospuesta_hasta", sa.Date(), nullable=True),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_por", sa.String(length=120), nullable=True),
        sa.Column("veces", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("negocio_id", "clave", name="uq_atencion_negocio_clave"),
    )
    op.create_index("ix_atencion_alertas_negocio_id", "atencion_alertas", ["negocio_id"])
    op.create_index("ix_atencion_alertas_clave", "atencion_alertas", ["clave"])

    # Nula a propósito en lo ya emitido: todo comprobante anterior está en
    # soles, y en soles no hay tipo de cambio que declarar.
    with op.batch_alter_table("comprobantes") as lote:
        lote.add_column(sa.Column("tipo_cambio", sa.String(length=16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("comprobantes") as lote:
        lote.drop_column("tipo_cambio")
    op.drop_index("ix_atencion_alertas_clave", table_name="atencion_alertas")
    op.drop_index("ix_atencion_alertas_negocio_id", table_name="atencion_alertas")
    op.drop_table("atencion_alertas")
    op.drop_table("tipos_de_cambio")
