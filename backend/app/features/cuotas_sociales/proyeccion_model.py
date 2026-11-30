from sqlalchemy import JSON, Column, Integer, Unicode

from app.core.database import Base


class ConfigProyeccionCuotaSocial(Base):
    """Paquetes privados de un operador, actualizados como una sola configuración."""

    __tablename__ = 'cuotas_sociales_proyeccion_config'

    operador_id = Column(Integer, primary_key=True, autoincrement=False)
    usuario = Column(Unicode(200), nullable=False)
    paquetes = Column(JSON, nullable=False)
    version = Column(Integer, nullable=False)

    __mapper_args__ = {'version_id_col': version}
