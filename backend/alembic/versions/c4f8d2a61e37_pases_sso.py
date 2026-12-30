"""pases_sso

Revision ID: c4f8d2a61e37
Revises: a7c3e91d5b20
Create Date: 2026-12-30 12:00:00

"""
from typing import Sequence, Union

from alembic import op

from app.features.sso.model import SsoTicket


revision: str = 'c4f8d2a61e37'
down_revision: Union[str, Sequence[str], None] = 'a7c3e91d5b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crea la tabla si init_db todavía no lo hizo."""
    SsoTicket.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Los pases vencen a los 30 segundos: no hay nada que conservar."""
    SsoTicket.__table__.drop(op.get_bind(), checkfirst=True)
