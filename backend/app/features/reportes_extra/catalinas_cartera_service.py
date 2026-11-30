"""Servicio solo lectura para Reporte 02: Cartera y Cuotas Catalinas (MV + Cobros)."""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from fastapi import HTTPException, status

from app.features.reportes_extra.catalinas_schemas import (
    CatalinasCarteraCuotaItem,
    CatalinasCarteraPrestamoItem,
    CatalinasCarteraRequest,
    CatalinasCarteraResponse,
    CatalinasCarteraResumen,
    DiagnosticoCartera,
    EstadoCuotaMv,
)
from app.integrations.oracle_client import oracle_client

SQL_MV_LAST_REFRESH = """
SELECT TO_CHAR(last_refresh_date, 'YYYY-MM-DD HH24:MI:SS') AS last_refresh
FROM all_mviews
WHERE owner = 'PRESTAPROD'
  AND mview_name = 'MV_PRESTAMOS_MORA_COMPLETA'
""".strip()

SQL_CARTERA_PRESTAMOS_MV = """
WITH
  params AS (
    SELECT
      CAST(:dnis AS VARCHAR2(4000))        AS dnis,
      TO_NUMBER(:idprestamo)               AS idprestamo,
      CAST(:periodo_desde AS VARCHAR2(6))  AS periodo_desde,
      CAST(:periodo_hasta AS VARCHAR2(6))  AS periodo_hasta
    FROM DUAL
  ),
  prestamos_base AS (
    SELECT /*+ MATERIALIZE */
      p.idprestamo,
      TRIM(per.documento_nro) AS dni,
      UPPER(TRIM(per.apellido || ' ' || per.nombre)) AS nombre_persona,
      NVL(ep.descripcion, 'SIN ESTADO') AS estado_prestamo,
      ROUND(NVL(p.importecuota, 0), 2) AS importe_cuota,
      NVL(p.plazo, 0) AS plazo,
      TRIM(p.idnumerodescuento) AS cbu
    FROM prestaprod.prestamo p
    JOIN prestaprod.persona per ON per.idpersona = p.idpersona
    LEFT JOIN prestaprod.estadoprestamo ep ON ep.idestadoprestamo = p.idestadoprestamo
    CROSS JOIN params par
    WHERE p.idprestador = 68
      AND p.idcanal = 12
      AND p.idestadoprestamo <> 16
      AND (par.idprestamo IS NULL OR p.idprestamo = par.idprestamo)
      AND (
        par.dnis IS NULL
        OR INSTR(',' || REPLACE(par.dnis, ' ', '') || ',', ',' || TRIM(per.documento_nro) || ',') > 0
      )
  ),
  mv_agg AS (
    SELECT
      pc.idprestamo,
      COUNT(*) AS cuotas_totales,
      SUM(CASE WHEN NVL(pc.saldocuota, 0) <= 0.005 THEN 1 ELSE 0 END) AS cuotas_saldadas,
      SUM(
        CASE
          WHEN NVL(pc.saldocuota, 0) > 0.005
           AND NVL(pc.saldocuota, 0) < NVL(pc.importecuota, 0) - 0.05
          THEN 1 ELSE 0
        END
      ) AS cuotas_parciales,
      SUM(
        CASE
          WHEN NVL(pc.saldocuota, 0) > 0.005
           AND NVL(pc.saldocuota, 0) >= NVL(pc.importecuota, 0) - 0.05
          THEN 1 ELSE 0
        END
      ) AS cuotas_impagas,
      ROUND(SUM(NVL(pc.importecuota, 0)), 2) AS saldo_total,
      ROUND(SUM(NVL(pc.saldocuota, 0)), 2) AS saldo_impago_mv
    FROM prestaprod.prestamocuotas pc
    JOIN prestamos_base pb ON pb.idprestamo = pc.idprestamo
    CROSS JOIN params par
    WHERE pc.idprestador = 68
      AND (par.periodo_desde IS NULL OR pc.periodohaber >= par.periodo_desde)
      AND (par.periodo_hasta IS NULL OR pc.periodohaber <= par.periodo_hasta)
    GROUP BY pc.idprestamo
  ),
  lotes_2023 AS (
    SELECT /*+ MATERIALIZE */ c.idcobro, c.fecharecepcion
    FROM prestaprod.cobro c
    WHERE c.idcanal = 12
      AND (
        c.periodo_haber >= '202301'
        OR (c.periodo_haber IS NULL AND c.fecharecepcion >= DATE '2023-01-01')
      )
  ),
  movs_68 AS (
    SELECT /*+ LEADING(l cd) USE_NL(cd) */
      cd.idprestamo,
      cd.periodohaber,
      cd.idestadocobro,
      cd.importe,
      l.fecharecepcion,
      NVL(pc.saldocuota, 1) AS saldocuota_ref,
      MAX(CASE WHEN cd.idestadocobro = 2 THEN l.fecharecepcion END)
        OVER (PARTITION BY cd.idprestamo, cd.periodohaber) AS ult_fecha_aplic
    FROM lotes_2023 l
    JOIN prestaprod.cobrodetalle cd ON cd.idcobro = l.idcobro
    JOIN prestamos_base pb ON pb.idprestamo = cd.idprestamo
    LEFT JOIN prestaprod.prestamocuotas pc
      ON pc.idprestador = 68
     AND pc.idprestamo = cd.idprestamo
     AND pc.periodohaber = cd.periodohaber
    CROSS JOIN params par
    WHERE cd.idprestador = 68
      AND cd.importe > 0
      AND (par.periodo_desde IS NULL OR cd.periodohaber >= par.periodo_desde)
      AND (par.periodo_hasta IS NULL OR cd.periodohaber <= par.periodo_hasta)
  ),
  cobros_68 AS (
    SELECT
      m.idprestamo,
      ROUND(SUM(CASE WHEN m.idestadocobro = 2 THEN m.importe ELSE 0 END), 2) AS total_aplicado,
      ROUND(
        SUM(
          CASE
            WHEN m.idestadocobro = 3
             AND (m.saldocuota_ref > 0.005 OR m.ult_fecha_aplic IS NULL OR m.fecharecepcion >= m.ult_fecha_aplic)
            THEN m.importe ELSE 0
          END
        ),
        2
      ) AS total_error_68,
      ROUND(
        SUM(
          CASE
            WHEN m.idestadocobro = 1
             AND (m.saldocuota_ref > 0.005 OR m.ult_fecha_aplic IS NULL OR m.fecharecepcion >= m.ult_fecha_aplic)
            THEN m.importe ELSE 0
          END
        ),
        2
      ) AS total_sin_aplicar,
      SUM(
        CASE
          WHEN m.idestadocobro IN (1, 3)
           AND (m.saldocuota_ref > 0.005 OR m.ult_fecha_aplic IS NULL OR m.fecharecepcion >= m.ult_fecha_aplic)
          THEN 1 ELSE 0
        END
      ) AS cant_err_68
    FROM movs_68 m
    GROUP BY m.idprestamo
  )
SELECT
  pb.dni,
  pb.nombre_persona,
  pb.idprestamo,
  pb.estado_prestamo,
  pb.importe_cuota,
  pb.plazo,
  NVL(m.cuotas_totales, 0) AS cuotas_totales,
  NVL(m.cuotas_saldadas, 0) AS cuotas_saldadas,
  NVL(m.cuotas_parciales, 0) AS cuotas_parciales,
  NVL(m.cuotas_impagas, 0) AS cuotas_impagas,
  NVL(m.saldo_total, 0) AS saldo_total,
  NVL(m.saldo_impago_mv, 0) AS saldo_impago_mv,
  NVL(c68.total_aplicado, 0) AS total_aplicado,
  NVL(c68.total_error_68, 0) AS total_error_68,
  NVL(c68.total_sin_aplicar, 0) AS total_sin_aplicar,
  NVL(c68.cant_err_68, 0) AS cant_err_68
FROM prestamos_base pb
LEFT JOIN mv_agg m ON m.idprestamo = pb.idprestamo
LEFT JOIN cobros_68 c68 ON c68.idprestamo = pb.idprestamo
CROSS JOIN params par
WHERE (par.periodo_desde IS NULL AND par.periodo_hasta IS NULL)
   OR NVL(m.cuotas_totales, 0) > 0
   OR NVL(c68.total_aplicado, 0) > 0
   OR NVL(c68.cant_err_68, 0) > 0
ORDER BY NVL(m.saldo_impago_mv, 0) DESC, NVL(c68.total_error_68, 0) DESC, pb.dni, pb.idprestamo
""".strip()

SQL_ERRORES_MENOS_UNO_CARTERA = """
WITH
  params AS (
    SELECT
      CAST(:dnis AS VARCHAR2(4000))        AS dnis,
      CAST(:periodo_desde AS VARCHAR2(6))  AS periodo_desde,
      CAST(:periodo_hasta AS VARCHAR2(6))  AS periodo_hasta
    FROM DUAL
  ),
  prestamos_68 AS (
    SELECT /*+ MATERIALIZE */
      TRIM(per.documento_nro) AS dni,
      TRIM(p.idnumerodescuento) AS cbu
    FROM prestaprod.prestamo p
    JOIN prestaprod.persona per ON per.idpersona = p.idpersona
    CROSS JOIN params par
    WHERE p.idprestador = 68
      AND p.idcanal = 12
      AND p.idestadoprestamo <> 16
      AND (
        par.dnis IS NULL
        OR INSTR(',' || REPLACE(par.dnis, ' ', '') || ',', ',' || TRIM(per.documento_nro) || ',') > 0
      )
  ),
  claves_68 AS (
    SELECT /*+ MATERIALIZE */ dni AS clave, dni
    FROM prestamos_68
    GROUP BY dni
    UNION
    SELECT cbu AS clave, MAX(dni) AS dni
    FROM prestamos_68
    WHERE cbu IS NOT NULL
    GROUP BY cbu
    HAVING COUNT(DISTINCT dni) = 1
  ),
  lotes_2023 AS (
    SELECT /*+ MATERIALIZE */ c.idcobro
    FROM prestaprod.cobro c
    CROSS JOIN params par
    WHERE c.idcanal = 12
      AND c.idtipocobro = 1
      AND c.periodo_haber >= GREATEST('202301', NVL(par.periodo_desde, '202301'))
      AND (par.periodo_hasta IS NULL OR c.periodo_haber <= par.periodo_hasta)
  )
SELECT /*+ LEADING(l cd) USE_NL(cd) */
  k.dni,
  ROUND(cd.importe, 2) AS importe
FROM lotes_2023 l
JOIN prestaprod.cobrodetalle cd ON cd.idcobro = l.idcobro
JOIN claves_68 k ON k.clave = TRIM(cd.numerodescuento)
WHERE cd.idprestador = -1
  AND cd.importe > 0
""".strip()

SQL_CARTERA_CUOTAS_MV = """
WITH
  params AS (
    SELECT
      CAST(:dnis AS VARCHAR2(4000))          AS dnis,
      TO_NUMBER(:idprestamo)                 AS idprestamo,
      CAST(:periodo_desde AS VARCHAR2(6))    AS periodo_desde,
      CAST(:periodo_hasta AS VARCHAR2(6))    AS periodo_hasta,
      CAST(:solo_novedades AS VARCHAR2(1))   AS solo_novedades
    FROM DUAL
  ),
  prestamos_base AS (
    SELECT /*+ MATERIALIZE */
      p.idprestamo,
      TRIM(per.documento_nro) AS dni,
      UPPER(TRIM(per.apellido || ' ' || per.nombre)) AS nombre_persona,
      NVL(ep.descripcion, 'SIN ESTADO') AS estado_prestamo,
      NVL(p.plazo, 0) AS plazo
    FROM prestaprod.prestamo p
    JOIN prestaprod.persona per ON per.idpersona = p.idpersona
    LEFT JOIN prestaprod.estadoprestamo ep ON ep.idestadoprestamo = p.idestadoprestamo
    CROSS JOIN params par
    WHERE p.idprestador = 68
      AND p.idcanal = 12
      AND p.idestadoprestamo <> 16
      AND (par.idprestamo IS NULL OR p.idprestamo = par.idprestamo)
      AND (
        par.dnis IS NULL
        OR INSTR(',' || REPLACE(par.dnis, ' ', '') || ',', ',' || TRIM(per.documento_nro) || ',') > 0
      )
  ),
  lotes_2023 AS (
    SELECT /*+ MATERIALIZE */
      c.idcobro,
      c.fecharecepcion,
      c.idtipocobro,
      tc.descripcion AS tipo_cobro
    FROM prestaprod.cobro c
    LEFT JOIN prestaprod.tipocobro tc ON tc.idtipocobro = c.idtipocobro
    WHERE c.idcanal = 12
      AND (
        c.periodo_haber >= '202301'
        OR (c.periodo_haber IS NULL AND c.fecharecepcion >= DATE '2023-01-01')
      )
  ),
  movs_cuota AS (
    SELECT /*+ LEADING(l cd) USE_NL(cd) */
      cd.idprestamo,
      cd.periodohaber,
      cd.idcobro,
      cd.idestadocobro,
      cd.importe,
      l.fecharecepcion,
      l.idtipocobro,
      l.tipo_cobro,
      NVL(pc.saldocuota, 1) AS saldocuota_ref,
      CASE
        WHEN cd.idestadocobro = 3 THEN NVL(cec.descripcion, 'Cod ' || ce.idcodigoerrorcobro)
        WHEN cd.idestadocobro = 1 THEN 'SIN APLICAR'
      END AS det_err,
      MAX(CASE WHEN cd.idestadocobro = 2 THEN l.fecharecepcion END)
        OVER (PARTITION BY cd.idprestamo, cd.periodohaber) AS ult_fecha_aplic
    FROM lotes_2023 l
    JOIN prestaprod.cobrodetalle cd ON cd.idcobro = l.idcobro
    JOIN prestamos_base pb ON pb.idprestamo = cd.idprestamo
    LEFT JOIN prestaprod.prestamocuotas pc
      ON pc.idprestador = 68
     AND pc.idprestamo = cd.idprestamo
     AND pc.periodohaber = cd.periodohaber
    LEFT JOIN prestaprod.cobroerr ce ON ce.idcobro = cd.idcobro AND ce.idcobroreg = cd.idcobroreg
    LEFT JOIN prestaprod.codigoerrorcobro cec ON cec.idcodigoerrorcobro = ce.idcodigoerrorcobro
    WHERE cd.idprestador = 68
      AND cd.importe > 0
  ),
  cobros_cuota AS (
    SELECT
      m.idprestamo,
      m.periodohaber,
      SUM(CASE WHEN m.idestadocobro = 2 THEN 1 ELSE 0 END) AS cant_aplic,
      ROUND(SUM(CASE WHEN m.idestadocobro = 2 THEN m.importe ELSE 0 END), 2) AS imp_aplic,
      MAX(CASE WHEN m.idestadocobro = 2 THEN m.idcobro END) AS ult_idcobro,
      MAX(CASE WHEN m.idestadocobro = 2 THEN TO_CHAR(m.fecharecepcion, 'YYYY-MM-DD') END) AS ult_fecha,
      MAX(CASE WHEN m.idestadocobro = 2 AND m.idtipocobro <> 1 THEN m.tipo_cobro END) AS ult_tipo_cobro,
      SUM(
        CASE
          WHEN m.idestadocobro IN (1, 3)
           AND (m.saldocuota_ref > 0.005 OR m.ult_fecha_aplic IS NULL OR m.fecharecepcion >= m.ult_fecha_aplic)
          THEN 1 ELSE 0
        END
      ) AS cant_err,
      ROUND(
        SUM(
          CASE
            WHEN m.idestadocobro IN (1, 3)
             AND (m.saldocuota_ref > 0.005 OR m.ult_fecha_aplic IS NULL OR m.fecharecepcion >= m.ult_fecha_aplic)
            THEN m.importe ELSE 0
          END
        ),
        2
      ) AS imp_err,
      MAX(
        CASE
          WHEN m.idestadocobro IN (1, 3)
           AND (m.saldocuota_ref > 0.005 OR m.ult_fecha_aplic IS NULL OR m.fecharecepcion >= m.ult_fecha_aplic)
          THEN m.det_err
        END
      ) AS det_err
    FROM movs_cuota m
    GROUP BY m.idprestamo, m.periodohaber
  )
SELECT * FROM (
  SELECT
    pb.dni,
    pb.nombre_persona,
    pb.idprestamo,
    pb.estado_prestamo,
    pb.plazo,
    pc.idcuota,
    pc.periodohaber,
    TO_CHAR(pc.fechavto, 'YYYY-MM-DD') AS fecha_vto,
    ROUND(NVL(pc.importecuota, 0), 2) AS importe_cuota,
    ROUND(NVL(pc.saldocuota, 0), 2) AS saldo_cuota,
    NVL(cc.cant_aplic, 0) AS cant_aplic,
    NVL(cc.imp_aplic, 0) AS imp_aplic,
    cc.ult_idcobro,
    cc.ult_fecha,
    cc.ult_tipo_cobro,
    NVL(cc.cant_err, 0) AS cant_err,
    NVL(cc.imp_err, 0) AS imp_err,
    cc.det_err
  FROM prestaprod.prestamocuotas pc
  JOIN prestamos_base pb ON pb.idprestamo = pc.idprestamo
  LEFT JOIN cobros_cuota cc ON cc.idprestamo = pc.idprestamo AND cc.periodohaber = pc.periodohaber
  CROSS JOIN params par
  WHERE pc.idprestador = 68
    AND (par.periodo_desde IS NULL OR pc.periodohaber >= par.periodo_desde)
    AND (par.periodo_hasta IS NULL OR pc.periodohaber <= par.periodo_hasta)
    AND (
      par.solo_novedades = 'N'
      OR NVL(pc.saldocuota, 0) > 0.005
      OR NVL(cc.cant_err, 0) > 0
    )
  ORDER BY
    CASE WHEN NVL(pc.saldocuota, 0) > 0.005 THEN 0 ELSE 1 END,
    pc.periodohaber DESC,
    pb.dni,
    pb.idprestamo,
    pc.idcuota
)
WHERE ROWNUM <= 2500
""".strip()


def obtener_fecha_refresh_mv() -> Optional[str]:
    """Indica la fuente viva de cuotas utilizada (prestamocuotas en tiempo real)."""
    return "Tiempo real (prestamocuotas)"


def clasificar_diagnostico_prestamo(
    saldo_impago_mv: float,
    total_errores: float,
) -> DiagnosticoCartera:
    """Clasifica el estado operativo de un prestamo segun su saldo MV y errores de cobro."""
    tiene_saldo = saldo_impago_mv > 0.01
    tiene_errores = total_errores > 0.01
    if tiene_saldo and tiene_errores:
        return "ERROR_IMPUTABLE"
    if not tiene_saldo and tiene_errores:
        return "POSIBLE_SOBRANTE"
    if tiene_saldo:
        return "MORA_SIN_ERRORES"
    return "AL_DIA"


def _etiqueta_tipo_cobro(raw: object) -> Optional[str]:
    if not raw:
        return None
    texto = str(raw).strip().upper()
    if not texto:
        return None
    if "CANCELACION" in texto:
        return "Cancelación"
    if "MANUAL" in texto:
        return "Cobro manual"
    return texto.capitalize()


def clasificar_estado_cuota(importe_cuota: float, saldo_cuota: float) -> EstadoCuotaMv:
    if saldo_cuota <= 0.005:
        return "SALDADA"
    if importe_cuota > 0 and saldo_cuota < importe_cuota - 0.05:
        return "PAGO_PARCIAL"
    return "IMPAGA"


def _asignar_errores_menos_uno(
    prestamos_raw: list[dict[str, Any]],
    errores_menos_uno: list[tuple[str, float]],
) -> tuple[dict[int, float], dict[int, int]]:
    """Asocia cada Error -1 de un DNI solo si coincide con una cuota (o 2x/3x) de Catalinas."""
    por_dni: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in prestamos_raw:
        por_dni[item["dni"]].append(item)

    monto_por_prestamo: dict[int, float] = defaultdict(float)
    cant_por_prestamo: dict[int, int] = defaultdict(int)

    for dni, importe in errores_menos_uno:
        candidatos = por_dni.get(dni)
        if not candidatos:
            continue
        compatibles: list[tuple[float, int, dict[str, Any]]] = []
        for p in candidatos:
            cuota = float(p["importe_cuota"])
            if cuota <= 0:
                continue
            mejor_diff = min(abs(importe - cuota * k) for k in (1, 2, 3))
            margen = max(cuota * 0.05, 100.0)
            if mejor_diff <= margen:
                compatibles.append((mejor_diff, 0 if p["saldo_impago_mv"] > 0.01 else 1, p))
        if not compatibles:
            continue
        compatibles.sort(key=lambda item: (item[0], item[1]))
        mejor = compatibles[0][2]
        pid = int(mejor["idprestamo"])
        monto_por_prestamo[pid] = round(monto_por_prestamo[pid] + importe, 2)
        cant_por_prestamo[pid] += 1

    return monto_por_prestamo, cant_por_prestamo


def _armar_resumen_cartera(
    prestamos: list[CatalinasCarteraPrestamoItem],
    total_cuotas_mostradas: int,
) -> CatalinasCarteraResumen:
    prestamos_con_saldo = 0
    prestamos_error_imputable = 0
    prestamos_posible_sobrante = 0
    prestamos_al_dia = 0
    saldo_total_cartera = 0.0
    total_cuotas_plazo = 0
    total_cuotas_saldadas = 0
    total_cuotas_parciales = 0
    total_cuotas_impagas = 0
    saldo_impago_mv_total = 0.0
    total_aplicado_cobros = 0.0
    errores_imputables_monto = 0.0
    posible_sobrante_monto = 0.0

    for item in prestamos:
        saldo_total_cartera += item.saldo_total
        total_cuotas_plazo += item.cuotas_totales or item.plazo
        total_cuotas_saldadas += item.cuotas_saldadas
        total_cuotas_parciales += item.cuotas_parciales
        total_cuotas_impagas += item.cuotas_impagas
        saldo_impago_mv_total += item.saldo_impago_mv
        total_aplicado_cobros += item.total_aplicado
        total_err = item.total_error_68 + item.total_sin_aplicar + item.total_error_menos_uno
        if item.saldo_impago_mv > 0.01:
            prestamos_con_saldo += 1
        if item.diagnostico == "ERROR_IMPUTABLE":
            prestamos_error_imputable += 1
            errores_imputables_monto += total_err
        elif item.diagnostico == "POSIBLE_SOBRANTE":
            prestamos_posible_sobrante += 1
            posible_sobrante_monto += total_err
        elif item.diagnostico == "AL_DIA":
            prestamos_al_dia += 1

    return CatalinasCarteraResumen(
        total_prestamos=len(prestamos),
        prestamos_con_saldo=prestamos_con_saldo,
        prestamos_error_imputable=prestamos_error_imputable,
        prestamos_posible_sobrante=prestamos_posible_sobrante,
        prestamos_al_dia=prestamos_al_dia,
        total_cuotas_mostradas=total_cuotas_mostradas,
        saldo_total_cartera=round(saldo_total_cartera, 2),
        total_cuotas_plazo=total_cuotas_plazo,
        total_cuotas_saldadas=total_cuotas_saldadas,
        total_cuotas_parciales=total_cuotas_parciales,
        total_cuotas_impagas=total_cuotas_impagas,
        saldo_impago_mv_total=round(saldo_impago_mv_total, 2),
        total_aplicado_cobros=round(total_aplicado_cobros, 2),
        errores_imputables_monto=round(errores_imputables_monto, 2),
        posible_sobrante_monto=round(posible_sobrante_monto, 2),
    )


class CatalinasCarteraService:
    """Ejecuta el Reporte 02 (Cartera y Cuotas Catalinas) en modo solo lectura."""

    def consultar_cartera(self, req: CatalinasCarteraRequest) -> CatalinasCarteraResponse:
        try:
            mv_refresh = obtener_fecha_refresh_mv()

            cols_p, rows_p = oracle_client.ejecutar_consulta(
                SQL_CARTERA_PRESTAMOS_MV,
                {
                    "dnis": req.dnis,
                    "idprestamo": req.idprestamo,
                    "periodo_desde": req.periodo_desde,
                    "periodo_hasta": req.periodo_hasta,
                },
            )
            prestamos_raw = [
                {
                    "dni": str(row["dni"] or "").strip(),
                    "nombre_persona": str(row["nombre_persona"]).strip() if row["nombre_persona"] else None,
                    "idprestamo": int(row["idprestamo"]),
                    "estado_prestamo": str(row["estado_prestamo"] or "SIN ESTADO").strip(),
                    "importe_cuota": round(float(row["importe_cuota"] or 0.0), 2),
                    "plazo": int(row["plazo"] or 0),
                    "cuotas_totales": int(row["cuotas_totales"] or 0),
                    "cuotas_saldadas": int(row["cuotas_saldadas"] or 0),
                    "cuotas_parciales": int(row["cuotas_parciales"] or 0),
                    "cuotas_impagas": int(row["cuotas_impagas"] or 0),
                    "saldo_total": round(float(row["saldo_total"] or 0.0), 2),
                    "saldo_impago_mv": round(float(row["saldo_impago_mv"] or 0.0), 2),
                    "total_aplicado": round(float(row["total_aplicado"] or 0.0), 2),
                    "total_error_68": round(float(row["total_error_68"] or 0.0), 2),
                    "total_sin_aplicar": round(float(row["total_sin_aplicar"] or 0.0), 2),
                    "cant_err_68": int(row["cant_err_68"] or 0),
                }
                for row in (dict(zip(cols_p, r)) for r in rows_p)
            ]

            _, rows_m1 = oracle_client.ejecutar_consulta(
                SQL_ERRORES_MENOS_UNO_CARTERA,
                {
                    "dnis": req.dnis,
                    "periodo_desde": req.periodo_desde,
                    "periodo_hasta": req.periodo_hasta,
                },
            )
            errores_m1 = [
                (str(r[0]).strip(), round(float(r[1] or 0.0), 2))
                for r in rows_m1
                if r[0] is not None
            ]
            monto_m1, cant_m1 = _asignar_errores_menos_uno(prestamos_raw, errores_m1)

            prestamos: list[CatalinasCarteraPrestamoItem] = []
            for p in prestamos_raw:
                pid = p["idprestamo"]
                err_m1 = round(monto_m1.get(pid, 0.0), 2)
                total_err = round(p["total_error_68"] + p["total_sin_aplicar"] + err_m1, 2)
                diagnostico = clasificar_diagnostico_prestamo(p["saldo_impago_mv"], total_err)
                if req.solo_con_novedades and diagnostico == "AL_DIA" and not req.dnis and not req.idprestamo:
                    continue
                prestamos.append(
                    CatalinasCarteraPrestamoItem(
                        dni=p["dni"],
                        nombre_persona=p["nombre_persona"],
                        idprestamo=pid,
                        estado_prestamo=p["estado_prestamo"],
                        importe_cuota=p["importe_cuota"],
                        plazo=p["plazo"],
                        cuotas_totales=p["cuotas_totales"],
                        cuotas_saldadas=p["cuotas_saldadas"],
                        cuotas_parciales=p["cuotas_parciales"],
                        cuotas_impagas=p["cuotas_impagas"],
                        saldo_total=p["saldo_total"],
                        saldo_impago_mv=p["saldo_impago_mv"],
                        total_aplicado=p["total_aplicado"],
                        total_error_68=p["total_error_68"],
                        total_sin_aplicar=p["total_sin_aplicar"],
                        total_error_menos_uno=err_m1,
                        cantidad_errores=p["cant_err_68"] + cant_m1.get(pid, 0),
                        diagnostico=diagnostico,
                    )
                )

            solo_novedades_cuotas = "S" if (req.solo_con_novedades and not req.dnis and not req.idprestamo) else "N"
            cols_c, rows_c = oracle_client.ejecutar_consulta(
                SQL_CARTERA_CUOTAS_MV,
                {
                    "dnis": req.dnis,
                    "idprestamo": req.idprestamo,
                    "periodo_desde": req.periodo_desde,
                    "periodo_hasta": req.periodo_hasta,
                    "solo_novedades": solo_novedades_cuotas,
                },
            )
            cuotas: list[CatalinasCarteraCuotaItem] = []
            for raw_row in rows_c:
                row = dict(zip(cols_c, raw_row))
                imp = round(float(row["importe_cuota"] or 0.0), 2)
                saldo = round(float(row["saldo_cuota"] or 0.0), 2)
                cuotas.append(
                    CatalinasCarteraCuotaItem(
                        dni=str(row["dni"] or "").strip(),
                        nombre_persona=str(row["nombre_persona"]).strip() if row["nombre_persona"] else None,
                        idprestamo=int(row["idprestamo"]),
                        estado_prestamo=str(row["estado_prestamo"] or "SIN ESTADO").strip(),
                        idcuota=int(row["idcuota"]),
                        plazo=int(row["plazo"] or 0),
                        periodo_haber=str(row["periodohaber"] or "").strip(),
                        fecha_vto=str(row["fecha_vto"]).strip() if row["fecha_vto"] else None,
                        importe_cuota=imp,
                        saldo_cuota=saldo,
                        estado_cuota=clasificar_estado_cuota(imp, saldo),
                        cant_cobros_aplicados=int(row["cant_aplic"] or 0),
                        importe_aplicado=round(float(row["imp_aplic"] or 0.0), 2),
                        ultimo_idcobro=int(row["ult_idcobro"]) if row["ult_idcobro"] is not None else None,
                        ultima_fecha_cobro=str(row["ult_fecha"]).strip() if row["ult_fecha"] else None,
                        ultimo_tipo_cobro=_etiqueta_tipo_cobro(row.get("ult_tipo_cobro")),
                        cant_errores=int(row["cant_err"] or 0),
                        importe_errores=round(float(row["imp_err"] or 0.0), 2),
                        detalle_error=str(row["det_err"]).strip() if row["det_err"] else None,
                    )
                )

            resumen = _armar_resumen_cartera(prestamos, len(cuotas))
            return CatalinasCarteraResponse(
                mv_ultima_actualizacion=mv_refresh,
                parametros=req,
                resumen=resumen,
                prestamos=prestamos,
                cuotas=cuotas,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
