"""El segundo factor en las cuentas: secreto TOTP, estado y último paso usado.

Tres columnas y ningún dato que migrar: todas las cuentas arrancan sin el
segundo factor y cada quien lo activa desde su pantalla, confirmando con un
código válido. No existe el estado intermedio en el que la cuenta exige un
código que ningún teléfono tiene.

`totp_paso` guarda el paso de 30 segundos del último código aceptado. Es la
defensa contra la repetición: un código visto por encima del hombro no
sirve una segunda vez, ni siquiera dentro de su medio minuto.

Original:  segundo factor

Revision ID: 8f1c3b6d2a90
Revises: 2d7a9c04e5b1
Create Date: 2026-08-30

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8f1c3b6d2a90"
down_revision: str | Sequence[str] | None = "2d7a9c04e5b1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("usuarios") as lote:
        lote.add_column(sa.Column("totp_secreto", sa.String(length=200), nullable=True))
        lote.add_column(
            sa.Column("totp_activo", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        lote.add_column(
            sa.Column("totp_paso", sa.Integer(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("usuarios") as lote:
        lote.drop_column("totp_paso")
        lote.drop_column("totp_activo")
        lote.drop_column("totp_secreto")
