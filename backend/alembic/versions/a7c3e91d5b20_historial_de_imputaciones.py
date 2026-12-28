"""historial_de_imputaciones

Revision ID: a7c3e91d5b20
Revises: e7459ab821ce
Create Date: 2026-12-28 15:00:00

"""
from typing import Sequence, Union

from alembic import op

from app.features.imputaciones.model import OperacionImputacion, RegistroImputacion


revision: str = 'a7c3e91d5b20'
down_revision: Union[str, Sequence[str], None] = 'e7459ab821ce'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crea las tablas si init_db todavía no lo hizo."""
    conexion = op.get_bind()
    OperacionImputacion.__table__.create(conexion, checkfirst=True)
    RegistroImputacion.__table__.create(conexion, checkfirst=True)


def downgrade() -> None:
    """Conserva el historial: es la constancia de lo que se imputó."""
