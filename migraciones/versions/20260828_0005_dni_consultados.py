"""Los DNI ya consultados, para no volver a preguntarlos.

Lo mismo que ya se hacía con el RUC: un nombre no cambia de un día para
otro, y cada consulta al proveedor se paga. Guardarlos hace además que el
mismo DNI preguntado en un negocio no se vuelva a pagar en otro.

Se guarda el número y el nombre, que es exactamente lo que el negocio ya
está obligado a poner en el comprobante y a conservar.

Original:  dni consultados

Revision ID: 4b8e2f6c91d7
Revises: 9c4d1e8b7a02
Create Date: 2026-08-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b8e2f6c91d7"
down_revision: str | Sequence[str] | None = "9c4d1e8b7a02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "dni_consultados",
        sa.Column("numero", sa.String(length=8), nullable=False),
        sa.Column("consultado_en", sa.DateTime(), nullable=False),
        sa.Column("datos_json", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("numero"),
    )


def downgrade() -> None:
    op.drop_table("dni_consultados")
