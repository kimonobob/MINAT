"""Interfaz enlazada y llave cifrada: el sistema que abre el dueño.

Dos columnas en `negocios`:

- `interfaz`: qué sistema le diseñó MINAT a este negocio -su caja, su
  cocina, su salón-. El dueño lo abre desde su panel. Nulo = ninguno
  todavía.
- `llave`: la llave de acceso en claro, pero CIFRADA en reposo (como la
  clave del certificado). No autentica -eso lo hace la huella- sino que
  deja que MINAT le entregue al dueño su caja ya conectada, sin que la
  pegue a mano. Nula en lo existente; se rellena al rotar la llave.

Ambas nulas en todo lo que ya existe, que es lo correcto: nadie pierde
nada, y un negocio sin interfaz simplemente no muestra sistema.

Original:  interfaz del negocio

Revision ID: 7c2d9a4e1f38
Revises: 5e3a1c8f2b64
Create Date: 2026-09-05

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7c2d9a4e1f38"
down_revision: str | Sequence[str] | None = "5e3a1c8f2b64"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # En una PC de local, crear_tablas pudo agregar estas columnas antes que
    # Alembic (lo hace al arrancar). Agregarlas de nuevo reventaría.
    existentes = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("negocios")}
    nuevas = [
        columna
        for columna in (
            sa.Column("interfaz", sa.String(length=40), nullable=True),
            sa.Column("llave", sa.String(length=500), nullable=True),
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
        lote.drop_column("llave")
        lote.drop_column("interfaz")
