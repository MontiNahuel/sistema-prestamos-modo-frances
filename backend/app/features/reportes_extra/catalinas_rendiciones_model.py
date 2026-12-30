"""Excel de rendicion de Huarpes guardados completos, para reconstruir la cuenta de cada persona."""

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import relationship

from app.core.database import Base
from app.features.imputaciones.model import ID, ahora

_VIGENTE = "vigente = 1"


class CatalinasRendicion(Base):
    """Un Excel cargado. Al reemplazarlo o quitarlo queda sin vigencia, no se borra."""

    __tablename__ = "catalinas_rendiciones"

    id = Column(ID, primary_key=True, autoincrement=True)
    archivo = Column(String(200), nullable=False)
    periodo = Column(String(7), nullable=False)  # AAAA-MM que mas se repite en sus filas
    orden = Column(Integer, nullable=False, default=0)  # mas de uno si el mes vino en varios Excel
    huella = Column(String(64), nullable=False)  # del contenido: detecta el mismo Excel renombrado
    cantidad_filas = Column(Integer, nullable=False)
    importe_centavos = Column(BigInteger, nullable=False)
    vigente = Column(Boolean, nullable=False, default=True)
    usuario = Column(String(200), nullable=False)
    creado_en = Column(DateTime, nullable=False, default=ahora)
    anulado_por = Column(String(200), nullable=True)
    anulado_en = Column(DateTime, nullable=True)

    filas = relationship("CatalinasRendicionFila", back_populates="rendicion")

    __table_args__ = (
        # Dos cargas simultaneas no pueden contar dos veces el mismo Excel ni el mismo mes.
        Index("ux_catalinas_rendiciones_huella", "huella", unique=True,
              mssql_where=text(_VIGENTE), sqlite_where=text(_VIGENTE)),
        Index("ux_catalinas_rendiciones_periodo", "periodo", "orden", unique=True,
              mssql_where=text(_VIGENTE), sqlite_where=text(_VIGENTE)),
    )


class CatalinasRendicionFila(Base):
    __tablename__ = "catalinas_rendicion_filas"

    id = Column(ID, primary_key=True, autoincrement=True)
    rendicion_id = Column(ForeignKey("catalinas_rendiciones.id"), nullable=False, index=True)
    fila_excel = Column(Integer, nullable=False)
    fecha = Column(String(10), nullable=False)
    dni = Column(String(20), nullable=False, index=True)
    nombre = Column(String(200), nullable=True)
    importe_centavos = Column(BigInteger, nullable=False)

    rendicion = relationship("CatalinasRendicion", back_populates="filas")
