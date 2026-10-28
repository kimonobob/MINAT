"""Licencia (suscripción) del negocio: el candado de cobro.

Dos columnas en `negocios`:

- `licencia_token`: el código firmado que pegó el negocio al pagar.
- `licencia_hasta`: la fecha hasta la que vale, ya verificada, para decidir
  rápido si puede emitir sin re-verificar la firma en cada boleta.

Ambas nulas en lo existente: un negocio sin licencia no queda bloqueado por
esto solo -el bloqueo lo activa `MINAT_EXIGIR_LICENCIA`, apagado en beta-.

Original:  licencia del negocio

Revision ID: 9b4f1e2c7a05
Revises: 7c2d9a4e1f38
Create Date: 2026-09-05

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b4f1e2c7a05"
down_revision: str | Sequence[str] | None = "7c2d9a4e1f38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # En una PC de local, crear_tablas pudo agregar estas columnas antes que
    # Alembic (lo hace al arrancar). Agregarlas de nuevo reventaría.
    existentes = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("negocios")}
    nuevas = [
        columna
        for columna in (
            sa.Column("licencia_token", sa.String(length=600), nullable=True),
            sa.Column("licencia_hasta", sa.Date(), nullable=True),
        )
        if columna.name not in existentes
    ]
    if not nuevas:
        return
    with op.batch_alter_table("negocios") as lote:
        for columna in nuevas:
            lote.add_column(columna)


def downgrade() -> None:
    with op.batch_alter_table("negocios") as lote:
        lote.drop_column("licencia_hasta")
        lote.drop_column("licencia_token")
