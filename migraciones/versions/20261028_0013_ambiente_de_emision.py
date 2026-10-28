"""En qué ambiente emite la instalación: pruebas o producción.

Una tabla de una sola fila (`app/tributacion/ambiente.py`). La primera
emisión la llena; desde ahí la instalación no emite ni arranca en el otro
ambiente, para que comprobantes de prueba no terminen informados a SUNAT
como ventas.

Solo crea la tabla, y solo si no existe. Va en `SOLO_ESQUEMA`: la fila de una
instalación vieja la pone el arranque (`ambiente.reconocer`), no esta
migración.

Revision ID: 8a3e6f0c2d91
Revises: 6d2f8b1a4c37
Create Date: 2026-10-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8a3e6f0c2d91"
down_revision: str | Sequence[str] | None = "6d2f8b1a4c37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if "ambiente_de_emision" not in set(sa.inspect(op.get_bind()).get_table_names()):
        op.create_table(
            "ambiente_de_emision",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("ambiente", sa.String(length=20), nullable=False),
            sa.Column("desde", sa.DateTime(), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )


def downgrade() -> None:
    op.drop_table("ambiente_de_emision")
