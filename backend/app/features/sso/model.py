"""Pases de un solo uso para saltar a otro sistema."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, String

from app.core.database import Base


def ahora() -> datetime:
    """Hora UTC sin zona, como la guarda SQL Server."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SsoTicket(Base):
    """No guarda el código del pase, sólo su huella. La sesión queda cifrada con ese código."""

    __tablename__ = "sso_tickets"

    huella = Column(String(64), primary_key=True)
    destino = Column(String(60), nullable=False)
    usuario = Column(String(200), nullable=False)
    sesion_cifrada = Column(String(500), nullable=False)
    expira_en = Column(DateTime, nullable=False, index=True)
