"""La personalización del papel que cada negocio le entrega al cliente.

Solo lo que es del negocio: su logo, su teléfono, su despedida y el ancho
del rollo. El cuerpo legal del ticket —denominación, RUC, detalle, IGV,
importe en letras, valor resumen y QR— no vive acá y no se puede apagar.

Un negocio sin fila en esta tabla imprime el ticket de fábrica, que es
correcto. Por eso no hay que rellenar nada al aplicar la migración.

Original:  plantilla del ticket

Revision ID: 9c4d1e8b7a02
Revises: 7f2b0c5ae441
Create Date: 2026-08-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9c4d1e8b7a02"
down_revision: str | Sequence[str] | None = "7f2b0c5ae441"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "plantillas_ticket",
        sa.Column("negocio_id", sa.Integer(), nullable=False),
        sa.Column("ancho_mm", sa.Integer(), nullable=False),
        sa.Column("logo", sa.Text(), nullable=True),
        sa.Column("cabecera_json", sa.Text(), nullable=False),
        sa.Column("pie_json", sa.Text(), nullable=False),
        sa.Column("actualizado_en", sa.DateTime(), nullable=False),
        sa.Column("actualizado_por", sa.String(length=120), nullable=True),
        sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
        sa.PrimaryKeyConstraint("negocio_id"),
    )


def downgrade() -> None:
    op.drop_table("plantillas_ticket")
