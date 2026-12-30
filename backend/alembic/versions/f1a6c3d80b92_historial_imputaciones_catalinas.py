"""historial_imputaciones_catalinas

Revision ID: f1a6c3d80b92
Revises: c4f8d2a61e37
Create Date: 2026-12-30 18:00:00

"""
from typing import Sequence, Union

from alembic import op

from app.features.reportes_extra.catalinas_imputaciones_model import CatalinasImputacion


revision: str = 'f1a6c3d80b92'
down_revision: Union[str, Sequence[str], None] = 'c4f8d2a61e37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crea la tabla si init_db todavía no lo hizo."""
    CatalinasImputacion.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Conserva el historial: es la constancia de lo que se imputó."""
