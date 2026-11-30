"""Servicio solo lectura para Reporte 03: carga datos de Oracle y ejecuta el simulador."""

from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Sequence

from fastapi import HTTPException, status

from app.features.reportes_extra.catalinas_cartera_service import obtener_fecha_refresh_mv
from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    CuotaMvOracle,
    LoteOracleInfo,
    simular_conciliacion_catalinas,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasConciliacionRequest,
    CatalinasConciliacionResponse,
)
from app.integrations.oracle_client import oracle_client

ORACLE_IN_CHUNK_SIZE = 800

SQL_LOTES_POR_PERIODOS = """
SELECT
  c.idcobro,
  c.periodo_haber,
  TO_CHAR(c.fecharecepcion, 'YYYY-MM-DD') AS fecha_recepcion
FROM prestaprod.cobro c
WHERE c.idcanal = 12
  AND c.idtipocobro = 1
  AND c.periodo_haber IN ({placeholders})
ORDER BY c.periodo_haber, c.fecharecepcion, c.idcobro
""".strip()


def _trocear(items: Sequence[str], size: int) -> Iterable[Sequence[str]]:
    for idx in range(0, len(items), size):
        yield items[idx : idx + size]


def _cargar_lotes_oracle(fechas: list[str], _margen_dias: int) -> list[LoteOracleInfo]:
    periodos = sorted({f.replace("-", "")[:6] for f in fechas if len(f) >= 7})
    if not periodos:
        return []
    binds = {f"p{i}": per for i, per in enumerate(periodos)}
    placeholders = ", ".join(f":p{i}" for i in range(len(periodos)))
    _, rows = oracle_client.ejecutar_consulta(
        SQL_LOTES_POR_PERIODOS.format(placeholders=placeholders),
        binds,
    )
    return [
        LoteOracleInfo(
            idcobro=int(r[0]),
            periodo_haber=str(r[1] or "").strip(),
            fecha_recepcion=str(r[2] or "").strip(),
        )
        for r in rows
        if r[0] is not None and r[1] is not None
    ]


def _cargar_cobros_detalle(idcobros: list[int], dnis: list[str]) -> list[CobroDetalleOracle]:
    if not idcobros or not dnis:
        return []

    resultados: list[CobroDetalleOracle] = []
    cobro_binds = {f"c{i}": cid for i, cid in enumerate(idcobros)}
    cobro_placeholders = ", ".join(f":c{i}" for i in range(len(idcobros)))

    for chunk_dnis in _trocear(dnis, ORACLE_IN_CHUNK_SIZE):
        dni_binds = {f"d{i}": dni for i, dni in enumerate(chunk_dnis)}
        dni_placeholders = ", ".join(f":d{i}" for i in range(len(chunk_dnis)))
        sql = f"""
        WITH cbu_dni AS (
          SELECT /*+ MATERIALIZE */
            TRIM(p.idnumerodescuento) AS cbu,
            MAX(TRIM(per.documento_nro)) AS dni_cbu
          FROM prestaprod.prestamo p
          JOIN prestaprod.persona per ON per.idpersona = p.idpersona
          WHERE p.idprestador = 68
            AND p.idcanal = 12
            AND p.idnumerodescuento IS NOT NULL
            AND TRIM(per.documento_nro) IN ({dni_placeholders})
          GROUP BY TRIM(p.idnumerodescuento)
          HAVING COUNT(DISTINCT TRIM(per.documento_nro)) = 1
        )
        SELECT
          cd.idcobro,
          cd.idcobroreg,
          COALESCE(
            TRIM(per.documento_nro),
            cb.dni_cbu,
            CASE WHEN REGEXP_LIKE(TRIM(cd.numerodescuento), '^[0-9]{{6,10}}$') THEN TRIM(cd.numerodescuento) END
          ) AS dni_res,
          cd.idprestador,
          cd.idprestamo,
          cd.idestadocobro,
          ROUND(cd.importe, 2) AS importe,
          cd.periodohaber,
          NVL(cec.descripcion, CASE WHEN ce.idcodigoerrorcobro IS NOT NULL THEN 'Cod ' || ce.idcodigoerrorcobro END) AS det_err
        FROM prestaprod.cobrodetalle cd
        LEFT JOIN prestaprod.prestamo p ON p.idprestamo = cd.idprestamo AND p.idprestador = cd.idprestador
        LEFT JOIN prestaprod.persona per ON per.idpersona = NVL(NULLIF(p.idpersona, -1), NULLIF(cd.idpersona, -1))
        LEFT JOIN cbu_dni cb ON cb.cbu = TRIM(cd.numerodescuento)
        LEFT JOIN prestaprod.cobroerr ce ON ce.idcobro = cd.idcobro AND ce.idcobroreg = cd.idcobroreg
        LEFT JOIN prestaprod.codigoerrorcobro cec ON cec.idcodigoerrorcobro = ce.idcodigoerrorcobro
        WHERE cd.idcobro IN ({cobro_placeholders})
          AND cd.idprestador IN (68, -1)
          AND cd.importe > 0
          AND COALESCE(
                TRIM(per.documento_nro),
                cb.dni_cbu,
                CASE WHEN REGEXP_LIKE(TRIM(cd.numerodescuento), '^[0-9]{{6,10}}$') THEN TRIM(cd.numerodescuento) END
              ) IN ({dni_placeholders})
        ORDER BY cd.idcobro, cd.idcobroreg
        """.strip()

        _, rows = oracle_client.ejecutar_consulta(sql, {**cobro_binds, **dni_binds})
        for r in rows:
            dni_val = str(r[2] or "").strip()
            if not dni_val:
                continue
            idprestamo_raw = r[4]
            idprestamo = int(idprestamo_raw) if (idprestamo_raw is not None and int(idprestamo_raw) > 0) else None
            resultados.append(
                CobroDetalleOracle(
                    idcobro=int(r[0]),
                    idcobroreg=int(r[1]),
                    dni=dni_val,
                    idprestador=int(r[3]),
                    idprestamo=idprestamo,
                    idestadocobro=int(r[5]),
                    importe=Decimal(str(round(float(r[6] or 0.0), 2))),
                    periodohaber_cuota=str(r[7]).strip() if r[7] else None,
                    detalle_error=str(r[8]).strip() if r[8] else None,
                )
            )
    return resultados


def _cargar_cuotas_mv_por_dnis(dnis: list[str]) -> list[CuotaMvOracle]:
    if not dnis:
        return []

    resultados: list[CuotaMvOracle] = []
    for chunk_dnis in _trocear(dnis, ORACLE_IN_CHUNK_SIZE):
        dni_binds = {f"d{i}": dni for i, dni in enumerate(chunk_dnis)}
        dni_placeholders = ", ".join(f":d{i}" for i in range(len(chunk_dnis)))
        sql = f"""
        SELECT
          TRIM(per.documento_nro) AS dni,
          UPPER(TRIM(per.apellido || ' ' || per.nombre)) AS nombre_persona,
          p.idprestamo,
          NVL(ep.descripcion, 'SIN ESTADO') AS estado_prestamo,
          ROUND(NVL(p.importecuota, pc.importecuota), 2) AS importe_cuota,
          pc.idcuota,
          pc.periodohaber,
          ROUND(NVL(pc.saldocuota, 0), 2) AS saldocuota
        FROM prestaprod.prestamo p
        JOIN prestaprod.persona per ON per.idpersona = p.idpersona
        JOIN prestaprod.prestamocuotas pc
          ON pc.idprestador = p.idprestador
         AND pc.idprestamo = p.idprestamo
        LEFT JOIN prestaprod.estadoprestamo ep ON ep.idestadoprestamo = p.idestadoprestamo
        WHERE p.idprestador = 68
          AND p.idcanal = 12
          AND p.idestadoprestamo <> 16
          AND TRIM(per.documento_nro) IN ({dni_placeholders})
        ORDER BY p.idprestamo, pc.periodohaber, pc.idcuota
        """.strip()

        _, rows = oracle_client.ejecutar_consulta(sql, dni_binds)
        for r in rows:
            resultados.append(
                CuotaMvOracle(
                    dni=str(r[0] or "").strip(),
                    nombre_persona=str(r[1]).strip() if r[1] else None,
                    idprestamo=int(r[2]),
                    estado_prestamo=str(r[3] or "SIN ESTADO").strip(),
                    importe_cuota=Decimal(str(round(float(r[4] or 0.0), 2))),
                    idcuota=int(r[5]),
                    periodohaber=str(r[6] or "").strip(),
                    saldocuota=Decimal(str(round(float(r[7] or 0.0), 2))),
                )
            )
    return resultados


class CatalinasConciliacionService:
    """Coordina lectura Oracle + motor de conciliacion virtual para el Reporte 03."""

    def simular_conciliacion(
        self, req: CatalinasConciliacionRequest
    ) -> CatalinasConciliacionResponse:
        try:
            mv_refresh = obtener_fecha_refresh_mv()
            fechas = sorted({fila.fecha for fila in req.filas})
            dnis = sorted({fila.dni for fila in req.filas})

            lotes_oracle = _cargar_lotes_oracle(fechas, req.margen_dias_lote)
            idcobros = sorted({lote.idcobro for lote in lotes_oracle})
            cobros_oracle = _cargar_cobros_detalle(idcobros, dnis)
            cuotas_mv = _cargar_cuotas_mv_por_dnis(dnis)

            lotes_detectados, resumen, filas_res, reconstruidos = simular_conciliacion_catalinas(
                filas_excel=req.filas,
                lotes_oracle=lotes_oracle,
                cobros_oracle=cobros_oracle,
                cuotas_mv=cuotas_mv,
                tolerancia_pct=req.tolerancia_pct,
                margen_dias_lote=req.margen_dias_lote,
            )

            return CatalinasConciliacionResponse(
                mv_ultima_actualizacion=mv_refresh,
                lotes_detectados=lotes_detectados,
                resumen=resumen,
                filas=filas_res,
                prestamos_reconstruidos=reconstruidos,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
