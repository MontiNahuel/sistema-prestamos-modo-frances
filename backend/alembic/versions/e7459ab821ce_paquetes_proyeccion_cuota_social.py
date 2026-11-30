"""Guardar los paquetes de proyección de cuota social por operador."""

import sqlalchemy as sa
from alembic import op

revision = 'e7459ab821ce'
down_revision = 'd4e2f8a1b305'
branch_labels = None
depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table('cuotas_sociales_proyeccion_config'):
        op.create_table(
            'cuotas_sociales_proyeccion_config',
            sa.Column('operador_id', sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column('usuario', sa.Unicode(200), nullable=False),
            sa.Column('paquetes', sa.JSON(), nullable=False),
            sa.Column('version', sa.Integer(), nullable=False),
        )


def downgrade():
    op.drop_table('cuotas_sociales_proyeccion_config')
