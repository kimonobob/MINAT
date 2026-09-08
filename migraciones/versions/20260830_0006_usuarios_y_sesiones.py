"""Cuentas de persona y sesiones, en vez de una llave compartida.

Hasta acá la consola estaba detrás de una sola `MINAT_ADMIN_KEY`. Servía con
un operador; con dos deja de servir, porque una llave compartida no se le
puede quitar a nadie sin quitársela a todos, y el registro no puede decir
quién miró los datos de qué contribuyente.

De la contraseña se guarda un `scrypt` con sus parámetros dentro, para poder
subir el coste más adelante sin invalidar las que ya existen. De la sesión
se guarda solo la huella del token: si alguien se lleva una copia de la
base, no se lleva con ella la forma de entrar.

La tabla nace vacía a propósito. La primera cuenta se crea desde el servidor
con `python -m scripts.crear_usuario`, nunca desde la web: un registro
abierto «hasta que exista el primer usuario» es una puerta que alguien
encuentra antes que tú.

Original:  usuarios y sesiones

Revision ID: 2d7a9c04e5b1
Revises: 4b8e2f6c91d7
Create Date: 2026-08-30

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2d7a9c04e5b1"
down_revision: str | Sequence[str] | None = "4b8e2f6c91d7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "usuarios",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("correo", sa.String(length=160), nullable=False),
        sa.Column("nombre", sa.String(length=120), nullable=False),
        sa.Column("contrasena_hash", sa.String(length=255), nullable=False),
        sa.Column("rol", sa.String(length=20), nullable=False),
        sa.Column("activo", sa.Boolean(), nullable=False),
        sa.Column("creado_en", sa.DateTime(), nullable=False),
        sa.Column("ultimo_ingreso", sa.DateTime(), nullable=True),
        sa.Column("intentos_fallidos", sa.Integer(), nullable=False),
        sa.Column("trabada_hasta", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_usuarios_correo", "usuarios", ["correo"], unique=True)

    op.create_table(
        "sesiones",
        sa.Column("id", sa.Integer(), nullable=False),
        # La huella del token, no el token. Sha-256 en hexadecimal: 64.
        sa.Column("huella", sa.String(length=64), nullable=False),
        sa.Column("usuario_id", sa.Integer(), nullable=False),
        sa.Column("creada_en", sa.DateTime(), nullable=False),
        sa.Column("vista_en", sa.DateTime(), nullable=False),
        sa.Column("expira_en", sa.DateTime(), nullable=False),
        sa.Column("origen", sa.String(length=60), nullable=True),
        sa.Column("agente", sa.String(length=200), nullable=True),
        sa.ForeignKeyConstraint(["usuario_id"], ["usuarios.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sesiones_huella", "sesiones", ["huella"], unique=True)
    op.create_index("ix_sesiones_usuario_id", "sesiones", ["usuario_id"])


def downgrade() -> None:
    op.drop_index("ix_sesiones_usuario_id", table_name="sesiones")
    op.drop_index("ix_sesiones_huella", table_name="sesiones")
    op.drop_table("sesiones")
    op.drop_index("ix_usuarios_correo", table_name="usuarios")
    op.drop_table("usuarios")
