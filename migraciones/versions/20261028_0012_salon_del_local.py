"""El salón del local: equipos enlazados, estado compartido y presencia.

Tres tablas para que la caja, el mozo y la cocina se sincronicen por MINAT,
en la PC del local, en lugar de Supabase (ver `app/negocios/salon.py`):

- `equipos_del_local`: cada tablet, monitor o caja enlazada, con la huella
  de su llave (o del código de un solo uso mientras espera).
- `estado_del_local`: una fila por sede, con todo el salón y su revisión.
- `presencia_en_el_local`: la última marca de vida de cada equipo.

Solo crea tablas, y solo si no existen: en una base de escritorio
`crear_tablas` pudo haberlas creado ya. Va en `SOLO_ESQUEMA`.

Revision ID: 6d2f8b1a4c37
Revises: 3e7a5c1d9b20
Create Date: 2026-10-28

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6d2f8b1a4c37"
down_revision: str | Sequence[str] | None = "3e7a5c1d9b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    existentes = set(sa.inspect(op.get_bind()).get_table_names())

    if "equipos_del_local" not in existentes:
        op.create_table(
            "equipos_del_local",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("negocio_id", sa.Integer(), nullable=False),
            sa.Column("nombre", sa.String(length=60), nullable=False),
            sa.Column("creado_en", sa.DateTime(), nullable=False),
            sa.Column("codigo_huella", sa.String(length=64), nullable=True),
            sa.Column("codigo_vence_en", sa.DateTime(), nullable=True),
            sa.Column("llave_huella", sa.String(length=64), nullable=True),
            sa.Column("enlazado_en", sa.DateTime(), nullable=True),
            sa.Column("visto_en", sa.DateTime(), nullable=True),
            sa.Column("quitado_en", sa.DateTime(), nullable=True),
            sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_equipos_del_local_negocio_id", "equipos_del_local", ["negocio_id"])
        op.create_index(
            "ix_equipos_del_local_codigo_huella", "equipos_del_local", ["codigo_huella"]
        )
        op.create_index(
            "ix_equipos_del_local_llave_huella",
            "equipos_del_local",
            ["llave_huella"],
            unique=True,
        )

    if "estado_del_local" not in existentes:
        op.create_table(
            "estado_del_local",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("negocio_id", sa.Integer(), nullable=False),
            sa.Column("sede", sa.String(length=60), nullable=False),
            sa.Column("rev", sa.Integer(), nullable=False),
            sa.Column("datos", sa.Text(), nullable=False),
            sa.Column("actualizado_en", sa.DateTime(), nullable=False),
            sa.Column("actualizado_por", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
            sa.ForeignKeyConstraint(["actualizado_por"], ["equipos_del_local.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("negocio_id", "sede", name="uq_estado_del_local_sede"),
        )
        op.create_index("ix_estado_del_local_negocio_id", "estado_del_local", ["negocio_id"])

    if "presencia_en_el_local" not in existentes:
        op.create_table(
            "presencia_en_el_local",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("equipo_id", sa.Integer(), nullable=False),
            sa.Column("negocio_id", sa.Integer(), nullable=False),
            sa.Column("sede", sa.String(length=60), nullable=False),
            sa.Column("pantalla", sa.String(length=20), nullable=False),
            sa.Column("ticketera", sa.Boolean(), nullable=False),
            sa.Column("visto_en", sa.DateTime(), nullable=False),
            sa.ForeignKeyConstraint(["equipo_id"], ["equipos_del_local.id"]),
            sa.ForeignKeyConstraint(["negocio_id"], ["negocios.id"]),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("equipo_id", "sede", name="uq_presencia_equipo_sede"),
        )
        op.create_index(
            "ix_presencia_en_el_local_equipo_id", "presencia_en_el_local", ["equipo_id"]
        )
        op.create_index(
            "ix_presencia_en_el_local_negocio_id", "presencia_en_el_local", ["negocio_id"]
        )


def downgrade() -> None:
    op.drop_table("presencia_en_el_local")
    op.drop_table("estado_del_local")
    op.drop_table("equipos_del_local")
