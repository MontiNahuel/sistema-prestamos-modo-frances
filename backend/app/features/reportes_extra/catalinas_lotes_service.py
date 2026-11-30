"""Servicio modular solo lectura para Reporte 05: Auditoria de Lotes Huarpes (Canal 12 / Catalinas)."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Literal, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.reportes_extra.catalinas_conciliacion_engine import _fmt_periodo
from app.features.reportes_extra.catalinas_schemas import _normalizar_periodo_opcional
from app.integrations.oracle_client import oracle_client

ClasificacionLote = Literal["MASIVO", "SECUNDARIO", "CANCELACION", "MANUAL"]
EstadoDetalleLote = Literal["APLICADO", "ERROR", "SIN_APLICAR"]


class CatalinasLotesRequest(BaseModel):
    """Filtros para auditar lotes (IDCOBRO) de Huarpes Canal 12 con actividad Catalinas."""

    periodo_desde: str = Field(default="202501", description="Periodo inicial AAAAMM")
    periodo_hasta: Optional[str] = Field(
        default=None,
        description="Periodo final AAAAMM (vacio = hasta el ultimo disponible)",
    )
    incluir_cancelaciones: bool = Field(
        default=True,
        description="Incluye lotes de cancelacion anticipada (idtipocobro=7, periodo_haber NULL)",
    )

    @field_validator("periodo_desde", mode="before")
    @classmethod
    def validar_desde(cls, value: Optional[str]) -> str:
        norm = _normalizar_periodo_opcional(value, "periodo_desde")
        if not norm:
            raise ValueError("periodo_desde es obligatorio (formato AAAAMM).")
        return norm

    @field_validator("periodo_hasta", mode="before")
    @classmethod
    def validar_hasta(cls, value: Optional[str]) -> Optional[str]:
        return _normalizar_periodo_opcional(value, "periodo_hasta")

    @model_validator(mode="after")
    def validar_rango(self) -> "CatalinasLotesRequest":
        if self.periodo_hasta and self.periodo_hasta < self.periodo_desde:
            raise ValueError("periodo_hasta no puede ser anterior a periodo_desde.")
        return self


class CatalinasLoteAuditoriaItem(BaseModel):
    """Resumen auditable de un lote (IDCOBRO) de Canal 12 con metricas de Prestador 68."""

    idcobro: int
    periodo_haber: Optional[str] = None
    fecha_recepcion: Optional[str] = None
    idtipocobro: int
    tipo_cobro: str
    clasificacion: ClasificacionLote
    cant_registros_lote: int
    filas_aplicadas_68: int
    importe_aplicado_68: float
    filas_error_68: int
    importe_error_68: float
    filas_sin_aplicar_68: int
    importe_sin_aplicar_68: float
    cuota_min_periodo: Optional[str] = None
    cuota_max_periodo: Optional[str] = None
    alertas: list[str]


class CatalinasLotesResumen(BaseModel):
    """Indicadores globales de los lotes Huarpes consultados."""

    total_lotes: int
    lotes_masivos: int
    lotes_secundarios: int
    lotes_cancelacion: int
    lotes_manuales: int
    lotes_con_alertas: int
    meses_sin_lote_count: int
    importe_aplicado_total: float
    importe_errores_68_total: float


class CatalinasLotesResponse(BaseModel):
    """Respuesta completa del listado de lotes Huarpes (Reporte 05)."""

    parametros: CatalinasLotesRequest
    meses_sin_lote: list[str]
    resumen: CatalinasLotesResumen
    lotes: list[CatalinasLoteAuditoriaItem]


class CatalinasLoteDetalleItem(BaseModel):
    """Renglon individual de Prestador 68 dentro de un IDCOBRO."""

    idcobroreg: int
    dni: str
    nombre_persona: Optional[str] = None
    idprestamo: Optional[int] = None
    periodo_cuota: Optional[str] = None
    importe: float
    estado: EstadoDetalleLote
    detalle_error: Optional[str] = None


class CatalinasLoteDetalleResponse(BaseModel):
    """Detalle completo de registros Catalinas dentro de un IDCOBRO puntual."""

    idcobro: int
    periodo_haber: Optional[str] = None
    fecha_recepcion: Optional[str] = None
    tipo_cobro: str
    total_filas: int
    importe_aplicado: float
    importe_error: float
    importe_sin_aplicar: float
    filas: list[CatalinasLoteDetalleItem]


SQL_LOTES_HUARPES = """
SELECT
  c.idcobro,
  c.periodo_haber,
  TO_CHAR(c.fecharecepcion, 'YYYY-MM-DD') AS fecha_recepcion,
  NVL(c.idtipocobro, 0) AS idtipocobro,
  NVL(tc.descripcion, 'SIN TIPO') AS tipo_cobro,
  NVL(c.cantregistros, 0) AS cant_registros_lote,
  SUM(CASE WHEN cd.idestadocobro = 2 THEN 1 ELSE 0 END) AS filas_aplicadas_68,
  ROUND(SUM(CASE WHEN cd.idestadocobro = 2 THEN cd.importe ELSE 0 END), 2) AS importe_aplicado_68,
  SUM(CASE WHEN cd.idestadocobro = 3 THEN 1 ELSE 0 END) AS filas_error_68,
  ROUND(SUM(CASE WHEN cd.idestadocobro = 3 THEN cd.importe ELSE 0 END), 2) AS importe_error_68,
  SUM(CASE WHEN cd.idestadocobro = 1 THEN 1 ELSE 0 END) AS filas_sin_aplicar_68,
  ROUND(SUM(CASE WHEN cd.idestadocobro = 1 THEN cd.importe ELSE 0 END), 2) AS importe_sin_aplicar_68,
  MIN(cd.periodohaber) AS cuota_min_periodo,
  MAX(cd.periodohaber) AS cuota_max_periodo
FROM prestaprod.cobro c
JOIN prestaprod.cobrodetalle cd ON cd.idcobro = c.idcobro
LEFT JOIN prestaprod.tipocobro tc ON tc.idtipocobro = c.idtipocobro
WHERE c.idcanal = 12
  AND cd.idprestador = 68
  AND cd.importe > 0
  AND (
    (
      c.periodo_haber IS NOT NULL
      AND c.periodo_haber >= :periodo_desde
      AND (:periodo_hasta IS NULL OR c.periodo_haber <= :periodo_hasta)
    )
    OR (
      :incluir_cancelaciones = 'S'
      AND c.periodo_haber IS NULL
      AND c.fecharecepcion >= TO_DATE(:periodo_desde || '01', 'YYYYMMDD')
      AND (:periodo_hasta IS NULL OR c.fecharecepcion < ADD_MONTHS(TO_DATE(:periodo_hasta || '01', 'YYYYMMDD'), 1))
    )
  )
GROUP BY
  c.idcobro,
  c.periodo_haber,
  c.fecharecepcion,
  c.idtipocobro,
  tc.descripcion,
  c.cantregistros
ORDER BY
  NVL(c.periodo_haber, TO_CHAR(c.fecharecepcion, 'YYYYMM')) DESC,
  c.fecharecepcion DESC,
  c.idcobro DESC
""".strip()

SQL_LOTE_CABECERA = """
SELECT
  c.idcobro,
  c.periodo_haber,
  TO_CHAR(c.fecharecepcion, 'YYYY-MM-DD') AS fecha_recepcion,
  NVL(tc.descripcion, 'SIN TIPO') AS tipo_cobro
FROM prestaprod.cobro c
LEFT JOIN prestaprod.tipocobro tc ON tc.idtipocobro = c.idtipocobro
WHERE c.idcobro = :idcobro
  AND c.idcanal = 12
""".strip()

SQL_LOTE_DETALLE_68 = """
SELECT
  cd.idcobroreg,
  COALESCE(
    TRIM(per.documento_nro),
    CASE WHEN REGEXP_LIKE(TRIM(cd.numerodescuento), '^[0-9]{6,10}$') THEN TRIM(cd.numerodescuento) END,
    '-'
  ) AS dni,
  UPPER(TRIM(per.apellido || ' ' || per.nombre)) AS nombre_persona,
  cd.idprestamo,
  cd.periodohaber AS periodo_cuota,
  ROUND(cd.importe, 2) AS importe,
  cd.idestadocobro,
  NVL(cec.descripcion, CASE WHEN ce.idcodigoerrorcobro IS NOT NULL THEN 'Cod ' || ce.idcodigoerrorcobro END) AS detalle_error
FROM prestaprod.cobrodetalle cd
LEFT JOIN prestaprod.prestamo p ON p.idprestamo = cd.idprestamo AND p.idprestador = cd.idprestador
LEFT JOIN prestaprod.persona per ON per.idpersona = NVL(NULLIF(p.idpersona, -1), NULLIF(cd.idpersona, -1))
LEFT JOIN prestaprod.cobroerr ce ON ce.idcobro = cd.idcobro AND ce.idcobroreg = cd.idcobroreg
LEFT JOIN prestaprod.codigoerrorcobro cec ON cec.idcodigoerrorcobro = ce.idcodigoerrorcobro
WHERE cd.idcobro = :idcobro
  AND cd.idprestador = 68
  AND cd.importe > 0
ORDER BY
  CASE WHEN cd.idestadocobro = 2 THEN 2 ELSE 1 END,
  dni,
  cd.idcobroreg
""".strip()


def generar_secuencia_periodos(desde: str, hasta: str) -> list[str]:
    """Genera todos los periodos AAAAMM inclusivos entre desde y hasta."""
    if not desde or not hasta or hasta < desde:
        return []
    anio, mes = int(desde[:4]), int(desde[4:6])
    anio_fin, mes_fin = int(hasta[:4]), int(hasta[4:6])
    resultado: list[str] = []
    while (anio, mes) <= (anio_fin, mes_fin):
        resultado.append(f"{anio:04d}{mes:02d}")
        mes += 1
        if mes > 12:
            mes = 1
            anio += 1
    return resultado


def clasificar_lote_huarpes(
    idtipocobro: int,
    cant_registros_lote: int,
    periodo_haber: Optional[str],
) -> ClasificacionLote:
    if idtipocobro == 7 or periodo_haber is None:
        return "CANCELACION"
    if idtipocobro == 5:
        return "MANUAL"
    if cant_registros_lote >= 500:
        return "MASIVO"
    return "SECUNDARIO"


def _dias_demora_vs_periodo(periodo_haber: str, fecha_recepcion: str) -> Optional[int]:
    try:
        anio, mes = int(periodo_haber[:4]), int(periodo_haber[4:6])
        fin_mes_siguiente = date(anio + (1 if mes == 12 else 0), 1 if mes == 12 else mes + 1, 1)
        fecha_rec = date.fromisoformat(fecha_recepcion)
        return (fecha_rec - fin_mes_siguiente).days
    except ValueError:
        return None


def construir_auditoria_lotes(
    filas_raw: list[dict[str, object]],
    req: CatalinasLotesRequest,
) -> CatalinasLotesResponse:
    """Clasifica lotes y detecta anomalias (meses faltantes, desfases, falta de reimputacion)."""
    lotes_ente_por_periodo: Counter[str] = Counter()
    periodos_presentes: set[str] = set()
    for row in filas_raw:
        per = str(row["periodo_haber"]).strip() if row.get("periodo_haber") else None
        tipo = int(row.get("idtipocobro") or 0)
        if per:
            periodos_presentes.add(per)
            if tipo == 1:
                lotes_ente_por_periodo[per] += 1

    periodo_techo = req.periodo_hasta or (max(periodos_presentes) if periodos_presentes else req.periodo_desde)
    meses_esperados = generar_secuencia_periodos(req.periodo_desde, periodo_techo)
    meses_sin_lote = [m for m in meses_esperados if m not in periodos_presentes]

    lotes: list[CatalinasLoteAuditoriaItem] = []
    cnt_masivos = 0
    cnt_secundarios = 0
    cnt_cancelacion = 0
    cnt_manuales = 0
    cnt_alertas = 0
    imp_aplic_tot = 0.0
    imp_err_tot = 0.0

    for row in filas_raw:
        idcobro = int(row["idcobro"])
        periodo_haber = str(row["periodo_haber"]).strip() if row.get("periodo_haber") else None
        fecha_rec = str(row["fecha_recepcion"]).strip() if row.get("fecha_recepcion") else None
        idtipocobro = int(row.get("idtipocobro") or 0)
        tipo_cobro = str(row.get("tipo_cobro") or "SIN TIPO").strip()
        cant_reg = int(row.get("cant_registros_lote") or 0)
        f_aplic = int(row.get("filas_aplicadas_68") or 0)
        i_aplic = round(float(row.get("importe_aplicado_68") or 0.0), 2)
        f_err = int(row.get("filas_error_68") or 0)
        i_err = round(float(row.get("importe_error_68") or 0.0), 2)
        f_sin = int(row.get("filas_sin_aplicar_68") or 0)
        i_sin = round(float(row.get("importe_sin_aplicar_68") or 0.0), 2)
        c_min = str(row["cuota_min_periodo"]).strip() if row.get("cuota_min_periodo") else None
        c_max = str(row["cuota_max_periodo"]).strip() if row.get("cuota_max_periodo") else None

        clasif = clasificar_lote_huarpes(idtipocobro, cant_reg, periodo_haber)
        alertas: list[str] = []

        if periodo_haber is None:
            alertas.append("Sin período haber (cancelación anticipada)")
        else:
            if c_max and c_max < periodo_haber:
                alertas.append(
                    f"Aplica cuotas solo hasta {_fmt_periodo(c_max)} (anterior al período {_fmt_periodo(periodo_haber)})"
                )
            if fecha_rec:
                demora = _dias_demora_vs_periodo(periodo_haber, fecha_rec)
                if demora is not None and demora > 45:
                    alertas.append(f"Cargado con demora ({demora} días después de {_fmt_periodo(periodo_haber)})")
            if idtipocobro == 1 and lotes_ente_por_periodo[periodo_haber] == 1 and f_err > 0:
                alertas.append(f"Único lote del mes con {f_err} errores 68 (sin lote secundario)")

        if f_aplic == 0 and (f_err + f_sin) > 0:
            alertas.append("Sin cuotas aplicadas de Catalinas (solo errores / sin aplicar)")

        if clasif == "MASIVO":
            cnt_masivos += 1
        elif clasif == "SECUNDARIO":
            cnt_secundarios += 1
        elif clasif == "CANCELACION":
            cnt_cancelacion += 1
        else:
            cnt_manuales += 1

        if alertas:
            cnt_alertas += 1
        imp_aplic_tot += i_aplic
        imp_err_tot += i_err

        lotes.append(
            CatalinasLoteAuditoriaItem(
                idcobro=idcobro,
                periodo_haber=periodo_haber,
                fecha_recepcion=fecha_rec,
                idtipocobro=idtipocobro,
                tipo_cobro=tipo_cobro,
                clasificacion=clasif,
                cant_registros_lote=cant_reg,
                filas_aplicadas_68=f_aplic,
                importe_aplicado_68=i_aplic,
                filas_error_68=f_err,
                importe_error_68=i_err,
                filas_sin_aplicar_68=f_sin,
                importe_sin_aplicar_68=i_sin,
                cuota_min_periodo=c_min,
                cuota_max_periodo=c_max,
                alertas=alertas,
            )
        )

    resumen = CatalinasLotesResumen(
        total_lotes=len(lotes),
        lotes_masivos=cnt_masivos,
        lotes_secundarios=cnt_secundarios,
        lotes_cancelacion=cnt_cancelacion,
        lotes_manuales=cnt_manuales,
        lotes_con_alertas=cnt_alertas,
        meses_sin_lote_count=len(meses_sin_lote),
        importe_aplicado_total=round(imp_aplic_tot, 2),
        importe_errores_68_total=round(imp_err_tot, 2),
    )

    return CatalinasLotesResponse(
        parametros=req,
        meses_sin_lote=meses_sin_lote,
        resumen=resumen,
        lotes=lotes,
    )


class CatalinasLotesService:
    """Consulta lotes y detalle interno de Huarpes Canal 12 en modo solo lectura."""

    def listar_lotes(self, req: CatalinasLotesRequest) -> CatalinasLotesResponse:
        try:
            cols, rows = oracle_client.ejecutar_consulta(
                SQL_LOTES_HUARPES,
                {
                    "periodo_desde": req.periodo_desde,
                    "periodo_hasta": req.periodo_hasta,
                    "incluir_cancelaciones": "S" if req.incluir_cancelaciones else "N",
                },
            )
            filas_raw = [dict(zip(cols, r)) for r in rows]
            return construir_auditoria_lotes(filas_raw, req)
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

    def obtener_detalle_lote(self, idcobro: int) -> CatalinasLoteDetalleResponse:
        try:
            _, cab_rows = oracle_client.ejecutar_consulta(SQL_LOTE_CABECERA, {"idcobro": idcobro})
            if not cab_rows:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"No se encontró el lote #{idcobro} en Canal 12 (Huarpes).",
                )
            cab = cab_rows[0]
            cols, det_rows = oracle_client.ejecutar_consulta(SQL_LOTE_DETALLE_68, {"idcobro": idcobro})

            filas: list[CatalinasLoteDetalleItem] = []
            imp_aplic = 0.0
            imp_err = 0.0
            imp_sin = 0.0
            for raw in det_rows:
                row = dict(zip(cols, raw))
                imp = round(float(row["importe"] or 0.0), 2)
                est_num = int(row["idestadocobro"] or 0)
                if est_num == 2:
                    est: EstadoDetalleLote = "APLICADO"
                    imp_aplic += imp
                elif est_num == 1:
                    est = "SIN_APLICAR"
                    imp_sin += imp
                else:
                    est = "ERROR"
                    imp_err += imp

                pid_raw = row.get("idprestamo")
                pid = int(pid_raw) if (pid_raw is not None and int(pid_raw) > 0) else None
                filas.append(
                    CatalinasLoteDetalleItem(
                        idcobroreg=int(row["idcobroreg"]),
                        dni=str(row["dni"] or "-").strip(),
                        nombre_persona=str(row["nombre_persona"]).strip() if row.get("nombre_persona") else None,
                        idprestamo=pid,
                        periodo_cuota=str(row["periodo_cuota"]).strip() if row.get("periodo_cuota") else None,
                        importe=imp,
                        estado=est,
                        detalle_error=str(row["detalle_error"]).strip() if row.get("detalle_error") else None,
                    )
                )

            return CatalinasLoteDetalleResponse(
                idcobro=int(cab[0]),
                periodo_haber=str(cab[1]).strip() if cab[1] else None,
                fecha_recepcion=str(cab[2]).strip() if cab[2] else None,
                tipo_cobro=str(cab[3] or "SIN TIPO").strip(),
                total_filas=len(filas),
                importe_aplicado=round(imp_aplic, 2),
                importe_error=round(imp_err, 2),
                importe_sin_aplicar=round(imp_sin, 2),
                filas=filas,
            )
        except HTTPException:
            raise
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
