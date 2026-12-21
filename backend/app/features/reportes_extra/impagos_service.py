"""Listado de impagos de la base histórica Oracle."""

from datetime import date, datetime
import logging
from typing import Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from app.integrations.oracle_client import oracle_client

logger = logging.getLogger(__name__)

# Fuente: Sistemas/Consultas/Sist Prest/Listado de impagos.sql.
SQL_IMPAGOS = """
SELECT
    pcc.idprestador,
    pcc.idprestamo AS nro_prestamo,
    pcc.idcuota AS nro_cuota,
    TRIM(TO_CHAR(pc.periodohaber)) AS periodo_haber,
    pcc.importe,
    TRIM(TO_CHAR(per.documento_nro)) AS dni,
    pcc.fechamovimiento AS fecha_movimiento,
    c.idtipocobro AS tipo_impago
FROM prestaprod.cobro c
JOIN prestaprod.cobrodetalle cd ON cd.idcobro = c.idcobro
JOIN prestaprod.prestamocuentacorriente pcc
    ON pcc.idcobro = cd.idcobro AND pcc.idcobroreg = cd.idcobroreg
JOIN prestaprod.prestamo p
    ON p.idprestador = cd.idprestador AND p.idprestamo = cd.idprestamo
JOIN prestaprod.prestamocuotas pc
    ON pc.idprestador = pcc.idprestador AND pc.idprestamo = pcc.idprestamo
    AND pc.idcuota = pcc.idcuota
JOIN prestaprod.persona per ON per.idpersona = p.idpersona
WHERE c.idtipocobro IN (2, 4)
  AND pcc.fechamovimiento >= :fecha_desde
  AND pcc.fechamovimiento < CAST(:fecha_hasta AS DATE) + 1
"""


class FiltrosImpagos(BaseModel):
    fecha_desde: date
    fecha_hasta: date
    periodo_haber: str | None = Field(default=None, pattern=r"^[0-9]{4}(0[1-9]|1[0-2])$")
    dni: int | None = Field(default=None, ge=1, le=99999999)
    idprestador: int | None = Field(default=None, ge=1)
    nro_prestamo: int | None = Field(default=None, ge=1)
    tipo_impago: Literal[2, 4] | None = None

    @model_validator(mode="after")
    def validar_rango(self) -> Self:
        """Comprueba que las fechas estén en orden."""
        if self.fecha_desde > self.fecha_hasta:
            raise ValueError("La fecha desde debe ser anterior o igual a la fecha hasta.")
        return self


class ImpagoFila(BaseModel):
    idprestador: int
    nro_prestamo: int
    nro_cuota: int
    periodo_haber: str | None
    importe: float | None
    dni: str | None
    fecha_movimiento: datetime
    tipo_impago: Literal[2, 4]


def listar_impagos(filtros: FiltrosImpagos) -> list[ImpagoFila]:
    """Ejecuta el listado con los filtros ingresados, usando parámetros de Oracle."""
    condiciones = {
        "periodo_haber": "pc.periodohaber = :periodo_haber",
        "dni": "per.documento_nro = :dni",
        "idprestador": "pcc.idprestador = :idprestador",
        "nro_prestamo": "pcc.idprestamo = :nro_prestamo",
        "tipo_impago": "c.idtipocobro = :tipo_impago",
    }
    params = filtros.model_dump(exclude_none=True)
    sql = SQL_IMPAGOS + "".join(
        f" AND {condicion}\n" for campo, condicion in condiciones.items() if campo in params
    )
    sql += """ORDER BY pcc.fechamovimiento, pcc.idprestador, pcc.idprestamo,
                       pcc.idcuota, pcc.idcobro, pcc.idcobroreg"""
    try:
        columnas, filas = oracle_client.ejecutar_consulta(sql, params, timeout_ms=60_000)
    except RuntimeError as exc:
        logger.exception("No se pudo consultar el listado de impagos en Oracle.")
        raise HTTPException(503, "No se pudo consultar el listado de impagos en Oracle.") from exc
    return [ImpagoFila.model_validate(dict(zip(columnas, fila, strict=True))) for fila in filas]
