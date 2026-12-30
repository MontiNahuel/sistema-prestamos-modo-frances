"""rendiciones_catalinas

Revision ID: a9d47e10c5f3
Revises: f1a6c3d80b92
Create Date: 2026-12-30 19:30:00

"""
from typing import Sequence, Union

from alembic import op

from app.features.reportes_extra.catalinas_rendiciones_model import (
    CatalinasRendicion,
    CatalinasRendicionFila,
)


revision: str = 'a9d47e10c5f3'
down_revision: Union[str, Sequence[str], None] = 'f1a6c3d80b92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crea las tablas si init_db todavía no lo hizo."""
    CatalinasRendicion.__table__.create(op.get_bind(), checkfirst=True)
    CatalinasRendicionFila.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Conserva los Excel guardados."""
