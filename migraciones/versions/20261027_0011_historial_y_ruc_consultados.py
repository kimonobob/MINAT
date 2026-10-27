"""Historial de estados de cada comprobante, y la tabla de RUC que faltaba.

Dos tablas:

- `comprobante_eventos`: un evento por cada cambio de estado o de código
  SUNAT de un comprobante (pendiente, pendiente con 0109, aceptado...). Lo
  escribe solo el hook `_anotar_cambios` de `app/negocios/comprobantes.py`.
- `ruc_consultados`: el modelo existía desde la consulta de RUC, pero nunca
  tuvo migración. Una base manejada con Alembic (la de un servidor) se
  quedaba sin ella; en las PC de los locales la creaba `crear_tablas`. La
  auditoría de MINAT 1.0 lo encontró comparando el esquema de las
  migraciones contra el de los modelos.

Las dos se crean solo si no existen: en una base de escritorio,
`crear_tablas` pudo haberlas creado ya, y una migración que revienta ahí
deja la base a medio camino.

No se rellena historia para los comprobantes que ya existían: no se sabe
por qué estados pasaron, y un evento inventado es peor que ninguno. Su
historial empieza con el próximo cambio.

Revision ID: 3e7a5c1d9b20
Revises: 9b4f1e2c7a05
Create Date: 2026-10-27

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3e7a5c1d9b20"
down_revision: str | Sequence[str] | None = "9b4f1e2c7a05"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    existentes = set(sa.inspect(op.get_bind()).get_table_names())

    if "ruc_consultados" not in existentes:
        op.create_table(
            "ruc_consultados",
            sa.Column("ruc", sa.String(length=11), nullable=False),
            sa.Column("consultado_en", sa.DateTime(), nullable=False),
            sa.Column("datos_json", sa.Text(), nullable=False),
            sa.PrimaryKeyConstraint("ruc"),
        )

    if "comprobante_eventos" not in existentes:
        op.create_table(
            "comprobante_eventos",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("comprobante_id", sa.Integer(), nullable=False),
            sa.Column("en", sa.DateTime(), nullable=False),
            sa.Column("estado", sa.String(length=30), nullable=False),
            sa.Column("estado_anterior", sa.String(length=30), nullable=True),
            sa.Column("codigo_sunat", sa.String(length=10), nullable=True),
            sa.Column("detalle", sa.String(length=500), nullable=True),
            sa.ForeignKeyConstraint(["comprobante_id"], ["comprobantes.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(
            "ix_comprobante_eventos_comprobante_id",
            "comprobante_eventos",
            ["comprobante_id"],
        )


def downgrade() -> None:
    # Solo se deshace el historial. `ruc_consultados` pudo existir antes de
    # esta migración (creada por crear_tablas) y borrarla perdería datos que
    # esta revisión no puso.
    op.drop_index("ix_comprobante_eventos_comprobante_id", table_name="comprobante_eventos")
    op.drop_table("comprobante_eventos")
