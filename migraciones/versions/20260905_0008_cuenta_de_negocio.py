"""Cuentas atadas a un negocio: el dueno del chifa entra solo a lo suyo.

Hasta aca toda cuenta era de MINAT y veia la cartera entera. Con esto una
cuenta puede pertenecer a un negocio (`negocio_id`): entra a lo suyo,
configura su certificado y su ticket, saca el enlace de su caja, pero no ve
los demas ni crea negocios nuevos.

Columna nula en todo lo existente, que es lo correcto: las cuentas de hoy
-la tuya, la de quien te ayude- son de MINAT y siguen viendo todo.

Original:  cuenta de negocio

Revision ID: 5e3a1c8f2b64
Revises: 8f1c3b6d2a90
Create Date: 2026-09-05

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5e3a1c8f2b64"
down_revision: str | Sequence[str] | None = "8f1c3b6d2a90"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("usuarios") as lote:
        lote.add_column(sa.Column("negocio_id", sa.Integer(), nullable=True))
        lote.create_foreign_key(
            "fk_usuarios_negocio", "negocios", ["negocio_id"], ["id"]
        )
        lote.create_index("ix_usuarios_negocio_id", ["negocio_id"])


def downgrade() -> None:
    with op.batch_alter_table("usuarios") as lote:
        lote.drop_index("ix_usuarios_negocio_id")
        lote.drop_constraint("fk_usuarios_negocio", type_="foreignkey")
        lote.drop_column("negocio_id")
