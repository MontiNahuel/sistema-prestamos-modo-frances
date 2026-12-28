"""Historial de lo que el sistema francés imputó en CoopYa. Sólo se agregan operaciones."""

from datetime import datetime, timezone

from sqlalchemy import BigInteger, Boolean, Column, DateTime, ForeignKey, Index, Integer, LargeBinary, String, text
from sqlalchemy.orm import deferred, relationship

from app.core.database import Base

ID = BigInteger().with_variant(Integer, "sqlite")


def ahora() -> datetime:
    """Hora UTC sin zona, como la guarda SQL Server."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class OperacionImputacion(Base):
    """Un envío a CoopYa: una lista completa o un cobro manual."""

    __tablename__ = "imputaciones_operaciones"

    id = Column(ID, primary_key=True, autoincrement=True)
    entorno = Column(String(60), nullable=False)  # base de CoopYa donde se imputó
    banco = Column(String(10), nullable=False)
    tipo = Column(String(20), nullable=False)  # LISTA, LISTA_INCOMPLETA, LISTA_COMPLETADA, COBRO_MANUAL
    estado = Column(String(15), nullable=False, index=True)  # EN_CURSO, APLICADA, RECHAZADA, INCIERTA
    lista_banco = Column(Integer, nullable=False, index=True)
    lista_coopya = Column(Integer, nullable=True)  # distinta si el banco devolvió otro número
    registros = Column(Integer, nullable=False)
    cobrados = Column(Integer, nullable=False)
    cobrado_centavos = Column(BigInteger, nullable=False)
    detalle = Column(String(1000), nullable=False)
    archivo_nombre = Column(String(255), nullable=False)
    archivo_sha256 = Column(String(64), nullable=False)
    original = deferred(Column(LargeBinary, nullable=False))  # líneas como las mandó el banco
    enviado = deferred(Column(LargeBinary, nullable=True))  # lo que se cargó en CoopYa
    usuario_id = Column(Integer, nullable=False)
    usuario = Column(String(100), nullable=False)
    ip = Column(String(50), nullable=True)
    respuesta = Column(String(1000), nullable=True)
    inicio = Column(DateTime, nullable=False, default=ahora, index=True)
    fin = Column(DateTime, nullable=True)

    movimientos = relationship("RegistroImputacion", back_populates="operacion")


class RegistroImputacion(Base):
    """Cada renglón del banco incluido en una operación."""

    __tablename__ = "imputaciones_registros"

    id = Column(ID, primary_key=True, autoincrement=True)
    operacion_id = Column(ID, ForeignKey("imputaciones_operaciones.id"), nullable=False, index=True)
    entorno = Column(String(60), nullable=False)
    clave = Column(String(64), nullable=False)  # identidad del renglón del banco
    vigente = Column(Boolean, nullable=False, default=True)  # falso si CoopYa rechazó la operación
    referencia = Column(String(15), nullable=False)
    id_persona_banco = Column(BigInteger, nullable=False)
    id_persona = Column(Integer, nullable=True, index=True)
    cbu = Column(String(22), nullable=False)
    vencimiento = Column(String(8), nullable=False)
    importe_centavos = Column(BigInteger, nullable=False)
    resultado = Column(String(3), nullable=False)
    identificado_por = Column(String(20), nullable=True)  # LISTA, CBU_COOPYA, PLANILLA
    id_cuota = Column(Integer, nullable=True)
    haber = Column(String(7), nullable=True)
    id_movimiento = Column(Integer, nullable=True)
    repetido_con = Column(String(200), nullable=True)

    operacion = relationship("OperacionImputacion", back_populates="movimientos")

    __table_args__ = (
        # La base impide imputar dos veces el mismo renglón o cobrar dos veces la misma cuota.
        Index("ux_imputaciones_registro_vigente", "entorno", "clave", unique=True,
              mssql_where=text("vigente = 1"), sqlite_where=text("vigente = 1")),
        Index("ux_imputaciones_cuota_vigente", "entorno", "id_cuota", unique=True,
              mssql_where=text("vigente = 1 AND id_cuota IS NOT NULL"),
              sqlite_where=text("vigente = 1 AND id_cuota IS NOT NULL")),
    )
