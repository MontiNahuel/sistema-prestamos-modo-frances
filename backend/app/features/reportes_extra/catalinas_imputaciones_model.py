"""Historial de que fila de Excel de Catalinas se imputo a que cuota.

Oracle guarda el pago pero no de que fila salio. Sin este registro, el Reporte 08 solo puede
deducirlo por importe.
"""

from sqlalchemy import BigInteger, Boolean, Column, DateTime, Index, Integer, String, text

from app.core.database import Base
from app.features.imputaciones.model import ID, ahora

_FILA = "vigente = 1 AND origen <> 'DESCARTADA'"
_CUOTA = "vigente = 1 AND origen = 'CSV'"
_PAGO = "vigente = 1 AND origen = 'CONFIRMADA'"


class CatalinasImputacion(Base):
    """Nunca se borra: al anular queda `vigente` en falso con quien y cuando."""

    __tablename__ = "catalinas_imputaciones"

    id = Column(ID, primary_key=True, autoincrement=True)
    operacion = Column(String(36), nullable=False, index=True)  # agrupa lo registrado de una vez
    # CSV: salio en un archivo de imputacion. CONFIRMADA: una persona confirmo que el pago es de la
    # fila. DESCARTADA: una persona indico que ese pago NO es de la fila.
    origen = Column(String(12), nullable=False)
    vigente = Column(Boolean, nullable=False, default=True)
    archivo = Column(String(200), nullable=False)
    fila_excel = Column(Integer, nullable=False)
    fecha = Column(String(10), nullable=False)
    dni = Column(String(20), nullable=False, index=True)
    importe_centavos = Column(BigInteger, nullable=False)
    idprestamo = Column(BigInteger, nullable=False)
    haber_cuota = Column(String(6), nullable=True)
    importe_imputado_centavos = Column(BigInteger, nullable=False)
    idcobro = Column(BigInteger, nullable=True)  # pago de Oracle; vacio en las de CSV
    idcobroreg = Column(BigInteger, nullable=True)
    usuario = Column(String(200), nullable=False)
    creado_en = Column(DateTime, nullable=False, default=ahora)
    anulado_por = Column(String(200), nullable=True)
    anulado_en = Column(DateTime, nullable=True)

    __table_args__ = (
        # La base impide registrar dos veces la misma fila, cuota o pago aunque lleguen a la vez.
        Index("ux_catalinas_imputaciones_fila", "archivo", "fila_excel", "fecha", "dni",
              "importe_centavos", unique=True, mssql_where=text(_FILA), sqlite_where=text(_FILA)),
        Index("ux_catalinas_imputaciones_cuota", "idprestamo", "haber_cuota", unique=True,
              mssql_where=text(_CUOTA), sqlite_where=text(_CUOTA)),
        Index("ux_catalinas_imputaciones_pago", "idcobro", "idcobroreg", unique=True,
              mssql_where=text(_PAGO), sqlite_where=text(_PAGO)),
    )
