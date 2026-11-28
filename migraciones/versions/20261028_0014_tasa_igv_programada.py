"""Una tasa de IGV que empieza a regir sola en una fecha.

La de restaurantes MYPE cambia por ley el 1 de enero (10.5% en 2026, 15% en
2027). Dos columnas en `negocios`, vacías: nadie tiene una tasa programada
hasta que MINAT la programa (auditoría, AUD-04). Va en `SOLO_ESQUEMA`.

Revision ID: c4e9b2d7f610
Revises: 8a3e6f0c2d91
Create Date: 2026-10-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e9b2d7f610"
down_revision: str | Sequence[str] | None = "8a3e6f0c2d91"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    columnas = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("negocios")}
    with op.batch_alter_table("negocios") as tabla:
        if "tasa_igv_programada" not in columnas:
            tabla.add_column(sa.Column("tasa_igv_programada", sa.Numeric(5, 2), nullable=True))
        if "tasa_igv_desde" not in columnas:
            tabla.add_column(sa.Column("tasa_igv_desde", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("negocios") as tabla:
        tabla.drop_column("tasa_igv_desde")
        tabla.drop_column("tasa_igv_programada")
