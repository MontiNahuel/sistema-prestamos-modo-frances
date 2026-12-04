"""Servicio modular solo lectura para Reporte 04: Control Simple Excel Catalinas (Cobrado / No cobrado)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    CuotaMvOracle,
    EPSILON,
    LoteOracleInfo,
    _consumir_aplicado,
    _consumir_no_aplicado,
    _fmt_periodo,
    _fmt_pesos,
    _margen_tolerancia,
)
from app.features.reportes_extra.catalinas_conciliacion_service import (
    ORACLE_IN_CHUNK_SIZE,
    _cargar_cobros_detalle,
    _cargar_cuotas_mv_por_dnis,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasExcelFilaInput,
    CatalinasLoteDetectado,
    _normalizar_periodo_opcional,
)
from app.integrations.oracle_client import oracle_client

CERO = Decimal("0.00")

EstadoControlSimple = Literal["COBRADO", "NO_COBRADO"]
SubestadoNoCobrado = Literal["IMPORTE_EXACTO", "DENTRO_FLEXIBLE", "ATENCION"]

SQL_LOTES_DESDE_PERIODO = """
SELECT
  c.idcobro,
  c.periodo_haber,
  TO_CHAR(c.fecharecepcion, 'YYYY-MM-DD') AS fecha_recepcion,
  MAX(CASE WHEN cd.idprestador = 68 AND cd.idestadocobro = 2 AND cd.importe > 0 THEN cd.periodohaber END) AS max_cuota_68,
  NVL(c.cantregistros, 0) AS cant_registros
FROM prestaprod.cobro c
LEFT JOIN prestaprod.cobrodetalle cd ON cd.idcobro = c.idcobro AND cd.idprestador = 68
WHERE c.idcanal = 12
  AND c.idtipocobro IN (1, 5)
  AND c.periodo_haber IS NOT NULL
  AND c.periodo_haber >= :periodo_desde
GROUP BY c.idcobro, c.periodo_haber, c.fecharecepcion, c.cantregistros
ORDER BY c.periodo_haber, c.fecharecepcion, c.idcobro
""".strip()

SQL_LOTES_POR_PERIODOS_META = """
SELECT
  c.idcobro,
  c.periodo_haber,
  TO_CHAR(c.fecharecepcion, 'YYYY-MM-DD') AS fecha_recepcion,
  MAX(CASE WHEN cd.idprestador = 68 AND cd.idestadocobro = 2 AND cd.importe > 0 THEN cd.periodohaber END) AS max_cuota_68,
  NVL(c.cantregistros, 0) AS cant_registros
FROM prestaprod.cobro c
LEFT JOIN prestaprod.cobrodetalle cd ON cd.idcobro = c.idcobro AND cd.idprestador = 68
WHERE c.idcanal = 12
  AND c.idtipocobro IN (1, 5)
  AND c.periodo_haber IN ({placeholders})
GROUP BY c.idcobro, c.periodo_haber, c.fecharecepcion, c.cantregistros
ORDER BY c.periodo_haber, c.fecharecepcion, c.idcobro
""".strip()

SQL_PERIODOS_CON_LOTE = """
SELECT DISTINCT c.periodo_haber
FROM prestaprod.cobro c
WHERE c.idcanal = 12
  AND c.idtipocobro IN (1, 5)
  AND c.periodo_haber IS NOT NULL
""".strip()


def _dec(valor: float | int | Decimal) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_fecha_ar(fecha_iso: Optional[str]) -> str:
    if not fecha_iso:
        return ""
    partes = fecha_iso.split("-")
    return f"{partes[2]}/{partes[1]}/{partes[0]}" if len(partes) == 3 else fecha_iso


def _fmt_pct_ar(pct: float) -> str:
    return f"{pct:.2f}".replace(".", ",")


class CatalinasControlSimpleRequest(BaseModel):
    """Solicitud de control simple sobre un unico Excel de rendicion Catalinas."""

    filas: list[CatalinasExcelFilaInput] = Field(..., min_length=1, max_length=15000)
    periodo_oracle_override: Optional[str] = Field(
        default=None,
        description="Periodo haber opcional (AAAAMM) para fijar el punto de partida en Oracle",
    )
    haber_estricto: bool = Field(
        default=False,
        description="True: solo compara contra el periodo_haber base. False: busca tambien en periodos posteriores.",
    )
    usar_margen_flexible: bool = Field(
        default=False,
        description="True: habilita tolerancia porcentual sobre cobros y clasifica No cobrado (Dentro del flexible / Atencion).",
    )
    tolerancia_pct: float = Field(
        default=0.05,
        ge=0.0,
        le=1.0,
        description="Margen flexible en fraccion decimal (ej: 0.05 = 5%) usado cuando usar_margen_flexible=True.",
    )

    @field_validator("periodo_oracle_override", mode="before")
    @classmethod
    def validar_periodo_override(cls, value: Optional[str]) -> Optional[str]:
        return _normalizar_periodo_opcional(value, "periodo_oracle_override")


class CatalinasControlSimpleFilaResult(BaseModel):
    """Resultado binario fila por fila (Cobrado / No cobrado) con detalle Oracle y margen flexible."""

    fila_excel: int
    fecha: str
    dni: str
    nombre: Optional[str] = None
    importe: float
    estado: EstadoControlSimple
    cobrado_en_otro_periodo: bool = False
    subestado_flexible: Optional[SubestadoNoCobrado] = None
    importe_cercano: Optional[float] = None
    diferencia_importe: Optional[float] = None
    diferencia_pct: Optional[float] = None
    idcobro: Optional[int] = None
    periodo_haber_lote: Optional[str] = None
    fecha_recepcion_lote: Optional[str] = None
    idprestamo: Optional[int] = None
    cuota_periodo: Optional[str] = None
    numero_cuota: Optional[str] = None
    haber_imputacion_csv: Optional[str] = None
    importe_imputacion_csv: Optional[float] = None
    detalle_oracle: str


class CatalinasControlSimpleResumen(BaseModel):
    """Totales binarios cuadrados al centavo contra el Excel cargado."""

    archivo: str
    total_filas: int
    total_importe_excel: float
    cobrados: int
    importe_cobrados: float
    cobrados_mismo_periodo: int = 0
    importe_cobrados_mismo_periodo: float = 0.0
    cobrados_otro_periodo: int = 0
    importe_cobrados_otro_periodo: float = 0.0
    no_cobrados: int
    importe_no_cobrados: float
    no_cobrados_importe_exacto: int = 0
    importe_no_cobrados_importe_exacto: float = 0.0
    no_cobrados_dentro_flexible: int = 0
    importe_no_cobrados_dentro_flexible: float = 0.0
    no_cobrados_atencion: int = 0
    importe_no_cobrados_atencion: float = 0.0


class CatalinasControlSimpleResponse(BaseModel):
    """Respuesta completa del Reporte 04."""

    haber_estricto: bool = False
    usar_margen_flexible: bool = False
    tolerancia_pct: float = 0.0
    lotes_detectados: list[CatalinasLoteDetectado]
    periodos_sin_lote: list[str]
    periodos_posteriores_usados: list[str] = Field(default_factory=list)
    resumen: CatalinasControlSimpleResumen
    filas: list[CatalinasControlSimpleFilaResult]


def _formatear_error_cobrodetalle(
    mov: Optional[CobroDetalleOracle],
    tiene_lote: bool,
    periodo_buscado: str,
) -> str:
    """Devuelve el estado o error literal registrado en cobrodetalle / cobroerr."""
    if not tiene_lote:
        return f"Sin lote cargado en Oracle para {_fmt_periodo(periodo_buscado)}"
    if mov is None:
        return "No ingresado en el lote Oracle"
    if mov.idestadocobro == 2:
        return "APLICADO"
    if mov.idestadocobro == 1:
        return "SIN APLICAR (Error -1)" if mov.idprestador == -1 else "SIN APLICAR"
    prefijo = "Error -1" if mov.idprestador == -1 else "Error 68"
    return f"{prefijo}: {mov.detalle_error}" if mov.detalle_error else prefijo


def _meses_diferencia(desde_aaaamm: str, hasta_aaaamm: str) -> int:
    if len(desde_aaaamm) != 6 or len(hasta_aaaamm) != 6:
        return 0
    return (int(hasta_aaaamm[:4]) - int(desde_aaaamm[:4])) * 12 + (
        int(hasta_aaaamm[4:6]) - int(desde_aaaamm[4:6])
    )


def _consumir_aplicado_mismo_periodo(
    pool: list[CobroDetalleOracle],
    importe: Decimal,
    periodo_excel: str,
    tolerancia_pct: float = 0.0,
) -> list[CobroDetalleOracle]:
    """En el mismo periodo_haber, prioriza la cuota == mes del Excel antes que cuotas anteriores."""
    for idx, mov in enumerate(pool):
        if mov.periodohaber_cuota == periodo_excel and abs(mov.importe - importe) <= EPSILON:
            return [pool.pop(idx)]
    if tolerancia_pct > 0:
        margen = _margen_tolerancia(importe, tolerancia_pct)
        candidatos = [
            (abs(mov.importe - importe), idx)
            for idx, mov in enumerate(pool)
            if mov.periodohaber_cuota == periodo_excel and abs(mov.importe - importe) <= margen
        ]
        if candidatos:
            candidatos.sort(key=lambda item: item[0])
            return [pool.pop(candidatos[0][1])]
    return _consumir_aplicado(pool, importe, tolerancia_pct=tolerancia_pct)


def _cuota_habilitada_para_posterior(
    mov: CobroDetalleOracle,
    periodo_excel: str,
    periodo_lote: str,
    es_lote_masivo: bool,
    mes_excel_sin_lote: bool,
) -> bool:
    if mov.periodohaber_cuota is None:
        return True
    if mov.periodohaber_cuota > periodo_excel:
        return False
    if mov.periodohaber_cuota == periodo_excel:
        return True
    # Mora vieja (cuota < periodo_excel): evitar que un lote masivo de meses posteriores robe pagos
    diff_meses = _meses_diferencia(periodo_excel, periodo_lote)
    if not es_lote_masivo:
        return diff_meses <= 2
    return mes_excel_sin_lote and diff_meses <= 1


def _consumir_aplicado_en_posterior(
    pool: list[CobroDetalleOracle],
    importe: Decimal,
    periodo_excel: str,
    periodo_lote: str,
    es_lote_masivo: bool,
    mes_excel_sin_lote: bool,
    tolerancia_pct: float = 0.0,
) -> list[CobroDetalleOracle]:
    """Consume un cobro aplicado en lote posterior evitando cuotas futuras y robos de mora vieja."""
    habilitado = lambda mov: _cuota_habilitada_para_posterior(
        mov, periodo_excel, periodo_lote, es_lote_masivo, mes_excel_sin_lote
    )

    # 1) Coincidencia exacta con cuota del mismo mes del Excel
    for idx, mov in enumerate(pool):
        if mov.periodohaber_cuota == periodo_excel and abs(mov.importe - importe) <= EPSILON:
            return [pool.pop(idx)]

    # 2) Coincidencia exacta con cuota anterior habilitada (o sin dato de cuota)
    for idx, mov in enumerate(pool):
        if habilitado(mov) and abs(mov.importe - importe) <= EPSILON:
            return [pool.pop(idx)]

    # 3) Pago agrupado (2 o 3 cuotas del mismo prestamo) donde al menos una cuota este habilitada
    por_prestamo: dict[Optional[int], list[int]] = defaultdict(list)
    for idx, mov in enumerate(pool):
        por_prestamo[mov.idprestamo].append(idx)
    for indices in por_prestamo.values():
        if len(indices) < 2:
            continue
        for i in range(len(indices)):
            for j in range(i + 1, len(indices)):
                ia, ib = indices[i], indices[j]
                if (
                    abs(pool[ia].importe + pool[ib].importe - importe) <= EPSILON
                    and (habilitado(pool[ia]) or habilitado(pool[ib]))
                ):
                    b = pool.pop(ib)
                    a = pool.pop(ia)
                    return [a, b]
                for k in range(j + 1, len(indices)):
                    ic = indices[k]
                    if (
                        abs(pool[ia].importe + pool[ib].importe + pool[ic].importe - importe) <= EPSILON
                        and (habilitado(pool[ia]) or habilitado(pool[ib]) or habilitado(pool[ic]))
                    ):
                        c = pool.pop(ic)
                        b = pool.pop(ib)
                        a = pool.pop(ia)
                        return [a, b, c]

    # 4) Dentro de tolerancia % (priorizando cuota == periodo_excel y luego habilitadas)
    if tolerancia_pct > 0 and pool:
        margen = _margen_tolerancia(importe, tolerancia_pct)
        candidatos = [
            (0 if mov.periodohaber_cuota == periodo_excel else 1, abs(mov.importe - importe), idx)
            for idx, mov in enumerate(pool)
            if habilitado(mov) and abs(mov.importe - importe) <= margen
        ]
        if candidatos:
            candidatos.sort(key=lambda item: (item[0], item[1]))
            return [pool.pop(candidatos[0][2])]
    return []


def _buscar_error_en_lotes(
    lotes: list[LoteOracleInfo],
    dni: str,
    importe: Decimal,
    pool_err_68: dict[tuple[int, str], list[CobroDetalleOracle]],
    pool_err_m1: dict[tuple[int, str], list[CobroDetalleOracle]],
) -> tuple[Optional[CobroDetalleOracle], Optional[LoteOracleInfo]]:
    for lote in lotes:
        mov = _consumir_no_aplicado(pool_err_68[(lote.idcobro, dni)], importe)
        if mov is not None:
            return mov, lote
    for lote in lotes:
        mov = _consumir_no_aplicado(pool_err_m1[(lote.idcobro, dni)], importe)
        if mov is not None:
            return mov, lote
    return None, None


def _buscar_aplicado_en_posteriores(
    lotes_posteriores: list[LoteOracleInfo],
    dni: str,
    importe: Decimal,
    periodo_excel: str,
    pool_aplicados: dict[tuple[int, str], list[CobroDetalleOracle]],
    cant_registros_por_lote: dict[int, int],
    mes_excel_sin_lote: bool,
    tolerancia_pct: float = 0.0,
) -> tuple[list[CobroDetalleOracle], Optional[LoteOracleInfo]]:
    """Busca en lotes posteriores priorizando cuota == mes del Excel y filtrando robos de mora vieja."""
    for lote in lotes_posteriores:
        pool = pool_aplicados[(lote.idcobro, dni)]
        for idx, mov in enumerate(pool):
            if mov.periodohaber_cuota == periodo_excel and abs(mov.importe - importe) <= EPSILON:
                return [pool.pop(idx)], lote
    for lote in lotes_posteriores:
        es_masivo = cant_registros_por_lote.get(lote.idcobro, 0) >= 500
        consumidos = _consumir_aplicado_en_posterior(
            pool_aplicados[(lote.idcobro, dni)],
            importe,
            periodo_excel,
            lote.periodo_haber,
            es_masivo,
            mes_excel_sin_lote,
            tolerancia_pct=tolerancia_pct,
        )
        if consumidos:
            return consumidos, lote
    return [], None


def _es_lote_de_mes_anterior_huerfano(
    lote: LoteOracleInfo,
    periodo_excel: str,
    max_cuota_por_lote: dict[int, str],
    periodos_con_lote: set[str],
) -> bool:
    """Detecta lotes cargados bajo periodo P cuyas cuotas llegan solo hasta Q < P cuando Q no tiene lotes propios."""
    max_cuota = max_cuota_por_lote.get(lote.idcobro)
    if not max_cuota:
        return False
    return (
        max_cuota < lote.periodo_haber
        and max_cuota < periodo_excel
        and max_cuota not in periodos_con_lote
    )


def _metricas_diferencia(importe_excel: Decimal, importe_ref: Decimal) -> tuple[Decimal, float]:
    diff = importe_excel - importe_ref
    pct = round(float(abs(diff) / importe_ref * Decimal("100")), 2) if importe_ref > CERO else 0.0
    return diff, pct


def _armar_detalle_aplicado_mismo_periodo(
    importe_excel: Decimal, aplicados: list[CobroDetalleOracle]
) -> tuple[str, Optional[float], Optional[float], Optional[float]]:
    total_apl = sum((m.importe for m in aplicados), CERO)
    diff, pct = _metricas_diferencia(importe_excel, total_apl)
    if abs(diff) <= EPSILON:
        return "APLICADO", None, None, None
    signo = "+" if diff > CERO else "-"
    det = f"APLICADO por {_fmt_pesos(total_apl)} (dif. {signo}{_fmt_pesos(abs(diff))} · {_fmt_pct_ar(pct)}%)"
    return det, float(total_apl), float(diff), pct


def _armar_detalle_otro_periodo(
    lote: LoteOracleInfo,
    periodo_obj: str,
    tiene_lote_orig: bool,
    mov_err_orig: Optional[CobroDetalleOracle],
    importe_excel: Decimal,
    aplicados: list[CobroDetalleOracle],
) -> tuple[str, Optional[float], Optional[float], Optional[float]]:
    fecha_txt = f" · {_fmt_fecha_ar(lote.fecha_recepcion)}" if lote.fecha_recepcion else ""
    total_apl = sum((m.importe for m in aplicados), CERO)
    diff, pct = _metricas_diferencia(importe_excel, total_apl)
    dif_txt = ""
    imp_cerc: Optional[float] = None
    dif_val: Optional[float] = None
    pct_val: Optional[float] = None
    if abs(diff) > EPSILON:
        signo = "+" if diff > CERO else "-"
        dif_txt = f" por {_fmt_pesos(total_apl)} (dif. {signo}{_fmt_pesos(abs(diff))} · {_fmt_pct_ar(pct)}%)"
        imp_cerc, dif_val, pct_val = float(total_apl), float(diff), pct

    base = f"APLICADO{dif_txt} en haber {_fmt_periodo(lote.periodo_haber)} (lote #{lote.idcobro}{fecha_txt})"
    if not tiene_lote_orig:
        return f"{base} — Sin lote en {_fmt_periodo(periodo_obj)}", imp_cerc, dif_val, pct_val
    if mov_err_orig is not None:
        err_orig = _formatear_error_cobrodetalle(mov_err_orig, True, periodo_obj)
        return f"{base} — En {_fmt_periodo(periodo_obj)}: {err_orig}", imp_cerc, dif_val, pct_val
    return f"{base} — No figuraba en {_fmt_periodo(periodo_obj)}", imp_cerc, dif_val, pct_val


def _evaluar_margen_flexible_no_cobrado(
    importe_excel: Decimal,
    periodo_obj: str,
    cuotas_impagas_dni: list[CuotaMvOracle],
    tolerancia_pct: float,
    err_literal: str,
) -> tuple[SubestadoNoCobrado, Optional[int], Optional[str], Optional[float], Optional[float], Optional[float], str]:
    """Compara una fila No cobrado contra las cuotas impagas del DNI y clasifica Flexible vs Atencion."""
    mejor: Optional[tuple[Decimal, int, str, CuotaMvOracle, Decimal]] = None
    for cuota in cuotas_impagas_dni:
        candidatos_ref = [cuota.importe_cuota]
        if cuota.saldocuota > EPSILON and abs(cuota.saldocuota - cuota.importe_cuota) > EPSILON:
            candidatos_ref.append(cuota.saldocuota)
        for ref in candidatos_ref:
            if ref <= CERO:
                continue
            abs_diff = abs(importe_excel - ref)
            mismo_mes = 0 if cuota.periodohaber == periodo_obj else 1
            clave = (abs_diff, mismo_mes, cuota.periodohaber, cuota, ref)
            if mejor is None or clave[:3] < mejor[:3]:
                mejor = clave

    if mejor is None:
        return (
            "ATENCION",
            None,
            None,
            None,
            None,
            None,
            f"El importe difiere y está por fuera del porcentaje flexible — {err_literal}",
        )

    abs_diff, _, _, cuota_ref, importe_ref = mejor
    diff, pct = _metricas_diferencia(importe_excel, importe_ref)
    margen = _margen_tolerancia(importe_ref, tolerancia_pct)

    if abs_diff <= EPSILON:
        texto = (
            f"Excel {_fmt_pesos(importe_excel)} coincide con cuota impaga {_fmt_pesos(importe_ref)} "
            f"(préstamo #{cuota_ref.idprestamo}) — {err_literal}"
        )
        return (
            "IMPORTE_EXACTO",
            cuota_ref.idprestamo,
            _fmt_periodo(cuota_ref.periodohaber),
            float(importe_ref),
            float(diff),
            pct,
            texto,
        )

    if abs_diff <= margen:
        signo = "+" if diff > CERO else "-"
        texto = (
            f"Excel {_fmt_pesos(importe_excel)} vs cuota cercana {_fmt_pesos(importe_ref)} "
            f"(préstamo #{cuota_ref.idprestamo} · dif. {signo}{_fmt_pesos(abs_diff)} / {_fmt_pct_ar(pct)}%) — {err_literal}"
        )
        return (
            "DENTRO_FLEXIBLE",
            cuota_ref.idprestamo,
            _fmt_periodo(cuota_ref.periodohaber),
            float(importe_ref),
            float(diff),
            pct,
            texto,
        )

    texto_atencion = (
        f"El importe difiere y está por fuera del porcentaje flexible "
        f"(Excel {_fmt_pesos(importe_excel)} vs cuota más cercana {_fmt_pesos(importe_ref)} "
        f"en #{cuota_ref.idprestamo} · {_fmt_pct_ar(pct)}%) — {err_literal}"
    )
    return (
        "ATENCION",
        None,
        None,
        float(importe_ref),
        float(diff),
        pct,
        texto_atencion,
    )


def _asignar_cuota_fifo_csv(
    idprestamo: Optional[int],
    importe_excel: Decimal,
    tolerancia_pct: float,
    cuotas_impagas_por_prestamo: dict[int, list[CuotaMvOracle]],
    cuotas_asignadas_csv: set[tuple[int, str]],
) -> tuple[Optional[str], Optional[float]]:
    """Elige la cuota impaga mas vieja (FIFO) cuyo saldo coincide dentro del margen, sin repetir haber."""
    if idprestamo is None:
        return None, None
    for cuota in cuotas_impagas_por_prestamo.get(idprestamo, []):
        if not cuota.periodohaber or cuota.saldocuota <= EPSILON:
            continue
        clave = (idprestamo, cuota.periodohaber)
        if clave in cuotas_asignadas_csv:
            continue
        margen = _margen_tolerancia(cuota.saldocuota, tolerancia_pct)
        if abs(importe_excel - cuota.saldocuota) <= margen:
            cuotas_asignadas_csv.add(clave)
            return cuota.periodohaber, float(cuota.saldocuota)
    return None, None


def _motivo_sin_cuota_csv(
    idprestamo: Optional[int],
    cuotas_impagas_por_prestamo: dict[int, list[CuotaMvOracle]],
    cuotas_asignadas_csv: set[tuple[int, str]],
    err_literal: str,
) -> tuple[Optional[str], str]:
    """Devuelve (cuota_periodo_fmt, mensaje) cuando una fila no puede entrar al CSV y pasa a Atencion."""
    if idprestamo is not None:
        libres = [
            c
            for c in cuotas_impagas_por_prestamo.get(idprestamo, [])
            if c.periodohaber
            and c.saldocuota > EPSILON
            and (idprestamo, c.periodohaber) not in cuotas_asignadas_csv
        ]
        parcial = next(
            (c for c in libres if c.importe_cuota - c.saldocuota > EPSILON),
            None,
        )
        if parcial is not None:
            per_fmt = _fmt_periodo(parcial.periodohaber)
            return (
                per_fmt,
                f"Cuota {per_fmt} de #{idprestamo} ya tiene pago parcial previo "
                f"(saldo pendiente {_fmt_pesos(parcial.saldocuota)} de {_fmt_pesos(parcial.importe_cuota)}) — {err_literal}",
            )
        if any(pid == idprestamo for pid, _ in cuotas_asignadas_csv):
            return (
                None,
                f"Sin más cuotas impagas disponibles en #{idprestamo} "
                f"(las cuotas pendientes ya fueron cubiertas por filas previas de este Excel) — {err_literal}",
            )
        return (
            None,
            f"No hay cuota impaga disponible dentro del porcentaje flexible en #{idprestamo} — {err_literal}",
        )
    return (
        None,
        f"El importe difiere y está por fuera del porcentaje flexible — {err_literal}",
    )


def _cargar_lotes_desde_periodo(
    periodo_desde: str,
) -> tuple[list[LoteOracleInfo], dict[int, str], dict[int, int]]:
    _, rows = oracle_client.ejecutar_consulta(
        SQL_LOTES_DESDE_PERIODO, {"periodo_desde": periodo_desde}
    )
    lotes: list[LoteOracleInfo] = []
    max_cuotas: dict[int, str] = {}
    cant_registros: dict[int, int] = {}
    for r in rows:
        if r[0] is not None and r[1] is not None:
            cid = int(r[0])
            lotes.append(
                LoteOracleInfo(
                    idcobro=cid,
                    periodo_haber=str(r[1] or "").strip(),
                    fecha_recepcion=str(r[2] or "").strip(),
                )
            )
            if r[3]:
                max_cuotas[cid] = str(r[3]).strip()
            cant_registros[cid] = int(r[4] or 0)
    return lotes, max_cuotas, cant_registros


def _cargar_lotes_por_periodos_meta(
    fechas: list[str],
) -> tuple[list[LoteOracleInfo], dict[int, str], dict[int, int]]:
    periodos = sorted({f.replace("-", "")[:6] for f in fechas if len(f) >= 7})
    if not periodos:
        return [], {}, {}
    binds = {f"p{i}": per for i, per in enumerate(periodos)}
    placeholders = ", ".join(f":p{i}" for i in range(len(periodos)))
    _, rows = oracle_client.ejecutar_consulta(
        SQL_LOTES_POR_PERIODOS_META.format(placeholders=placeholders),
        binds,
    )
    lotes: list[LoteOracleInfo] = []
    max_cuotas: dict[int, str] = {}
    cant_registros: dict[int, int] = {}
    for r in rows:
        if r[0] is not None and r[1] is not None:
            cid = int(r[0])
            lotes.append(
                LoteOracleInfo(
                    idcobro=cid,
                    periodo_haber=str(r[1] or "").strip(),
                    fecha_recepcion=str(r[2] or "").strip(),
                )
            )
            if r[3]:
                max_cuotas[cid] = str(r[3]).strip()
            cant_registros[cid] = int(r[4] or 0)
    return lotes, max_cuotas, cant_registros


def _cargar_periodos_con_lote() -> set[str]:
    _, rows = oracle_client.ejecutar_consulta(SQL_PERIODOS_CON_LOTE, {})
    return {str(r[0]).strip() for r in rows if r[0]}


def _cargar_mapa_cuotas_por_prestamos(
    idprestamos: list[int],
) -> dict[tuple[int, str], tuple[int, int]]:
    """Devuelve mapa (idprestamo, periodohaber) -> (idcuota, plazo) para filas COBRADO."""
    if not idprestamos:
        return {}
    mapa: dict[tuple[int, str], tuple[int, int]] = {}
    for idx in range(0, len(idprestamos), ORACLE_IN_CHUNK_SIZE):
        chunk = idprestamos[idx : idx + ORACLE_IN_CHUNK_SIZE]
        binds = {f"pr{i}": pid for i, pid in enumerate(chunk)}
        placeholders = ", ".join(f":pr{i}" for i in range(len(chunk)))
        sql = f"""
        SELECT pc.idprestamo, pc.periodohaber, pc.idcuota, NVL(p.plazo, 0) AS plazo
        FROM prestaprod.prestamocuotas pc
        JOIN prestaprod.prestamo p
          ON p.idprestador = pc.idprestador
         AND p.idprestamo = pc.idprestamo
        WHERE pc.idprestador = 68
          AND pc.idprestamo IN ({placeholders})
        """.strip()
        _, rows = oracle_client.ejecutar_consulta(sql, binds)
        for r in rows:
            if r[0] is not None and r[1] and r[2] is not None:
                mapa[(int(r[0]), str(r[1]).strip())] = (int(r[2]), int(r[3] or 0))
    return mapa


def _formatear_numero_cuota(
    idprestamo: Optional[int],
    aplicados: list[CobroDetalleOracle],
    mapa_cuotas: dict[tuple[int, str], tuple[int, int]],
) -> Optional[str]:
    if not idprestamo or not mapa_cuotas:
        return None
    pares = []
    plazo = 0
    for mov in aplicados:
        if not mov.periodohaber_cuota:
            continue
        info = mapa_cuotas.get((idprestamo, mov.periodohaber_cuota))
        if info:
            idcuota, pl = info
            if idcuota not in pares:
                pares.append(idcuota)
            if pl > 0:
                plazo = pl
    if not pares:
        return None
    pares.sort()
    nums_txt = " + ".join(str(n) for n in pares)
    return f"{nums_txt} / {plazo}" if plazo > 0 else nums_txt


def _cargar_cobros_detalle_en_lotes(
    idcobros: list[int], dnis: list[str]
) -> list[CobroDetalleOracle]:
    if not idcobros or not dnis:
        return []
    acumulado: list[CobroDetalleOracle] = []
    for idx in range(0, len(idcobros), ORACLE_IN_CHUNK_SIZE):
        acumulado.extend(_cargar_cobros_detalle(idcobros[idx : idx + ORACLE_IN_CHUNK_SIZE], dnis))
    return acumulado


def evaluar_control_simple_catalinas(
    filas_excel: list[CatalinasExcelFilaInput],
    lotes_oracle: list[LoteOracleInfo],
    cobros_oracle: list[CobroDetalleOracle],
    *,
    periodo_oracle_override: Optional[str] = None,
    haber_estricto: bool = False,
    usar_margen_flexible: bool = False,
    tolerancia_pct: float = 0.05,
    cuotas_oracle: Optional[list[CuotaMvOracle]] = None,
    max_cuota_por_lote: Optional[dict[int, str]] = None,
    periodos_con_lote_oracle: Optional[set[str]] = None,
    cant_registros_por_lote: Optional[dict[int, int]] = None,
    mapa_cuotas_oracle: Optional[dict[tuple[int, str], tuple[int, int]]] = None,
) -> CatalinasControlSimpleResponse:
    """Cruza 1 a 1 cada fila Excel contra cobrodetalle; con margen flexible clasifica aplicables vs atencion."""
    tol_activa = tolerancia_pct if usar_margen_flexible else 0.0
    cant_reg_lote: dict[int, int] = dict(cant_registros_por_lote or {})
    mapa_cuotas: dict[tuple[int, str], tuple[int, int]] = dict(mapa_cuotas_oracle or {})
    if not mapa_cuotas and cuotas_oracle:
        plazos_por_prestamo: dict[int, int] = defaultdict(int)
        for c in cuotas_oracle:
            if c.idcuota > plazos_por_prestamo[c.idprestamo]:
                plazos_por_prestamo[c.idprestamo] = c.idcuota
        for c in cuotas_oracle:
            if c.periodohaber:
                mapa_cuotas[(c.idprestamo, c.periodohaber)] = (c.idcuota, plazos_por_prestamo[c.idprestamo])

    # Si no llegan metadatos precalculados desde SQL, los inferimos desde los cobros cargados
    max_cuotas_efectivas: dict[int, str] = dict(max_cuota_por_lote or {})
    for mov in cobros_oracle:
        if mov.idprestador == 68 and mov.idestadocobro == 2 and mov.periodohaber_cuota:
            prev = max_cuotas_efectivas.get(mov.idcobro)
            if prev is None or mov.periodohaber_cuota > prev:
                max_cuotas_efectivas[mov.idcobro] = mov.periodohaber_cuota

    lotes_por_periodo: dict[str, list[LoteOracleInfo]] = defaultdict(list)
    lotes_ordenados: list[LoteOracleInfo] = []
    for lote in lotes_oracle:
        if lote.periodo_haber:
            lotes_por_periodo[lote.periodo_haber].append(lote)
            lotes_ordenados.append(lote)

    periodos_con_lote: set[str] = set(periodos_con_lote_oracle or set()) | set(lotes_por_periodo.keys())

    # Regla 3: dentro de cada periodo, prioriza lotes propios (max_cuota >= periodo_haber) antes que desfasados
    for per_lote, lista in lotes_por_periodo.items():
        lista.sort(
            key=lambda item: (
                0 if (max_cuotas_efectivas.get(item.idcobro) is None or max_cuotas_efectivas[item.idcobro] >= per_lote) else 1,
                item.idcobro,
            )
        )
    lotes_ordenados.sort(key=lambda item: (item.periodo_haber, item.idcobro))

    def _lotes_validos_para_mes(periodo_obj: str, periodo_excel: str) -> list[LoteOracleInfo]:
        candidatos = lotes_por_periodo.get(periodo_obj, [])
        if not candidatos:
            return []
        tiene_lote_propio_del_mes = any(
            max_cuotas_efectivas.get(l.idcobro) is None
            or max_cuotas_efectivas[l.idcobro] >= periodo_obj
            for l in candidatos
        )
        if not tiene_lote_propio_del_mes:
            return candidatos
        return [
            lote
            for lote in candidatos
            if not _es_lote_de_mes_anterior_huerfano(
                lote, periodo_excel, max_cuotas_efectivas, periodos_con_lote
            )
        ]

    pool_aplicados: dict[tuple[int, str], list[CobroDetalleOracle]] = defaultdict(list)
    pool_err_68: dict[tuple[int, str], list[CobroDetalleOracle]] = defaultdict(list)
    pool_err_m1: dict[tuple[int, str], list[CobroDetalleOracle]] = defaultdict(list)
    for mov in cobros_oracle:
        key = (mov.idcobro, mov.dni)
        if mov.idprestador == 68 and mov.idestadocobro == 2:
            pool_aplicados[key].append(mov)
        elif mov.idprestador == 68 and mov.idestadocobro in (1, 3):
            pool_err_68[key].append(mov)
        elif mov.idprestador == -1:
            pool_err_m1[key].append(mov)

    cuotas_impagas_por_dni: dict[str, list[CuotaMvOracle]] = defaultdict(list)
    cuotas_impagas_por_prestamo: dict[int, list[CuotaMvOracle]] = defaultdict(list)
    if usar_margen_flexible and cuotas_oracle:
        for cuota in cuotas_oracle:
            if cuota.saldocuota > EPSILON:
                cuotas_impagas_por_dni[cuota.dni].append(cuota)
                cuotas_impagas_por_prestamo[cuota.idprestamo].append(cuota)
        for lista_c in cuotas_impagas_por_prestamo.values():
            lista_c.sort(key=lambda c: (c.periodohaber, c.idcuota))

    filas_ordenadas = sorted(filas_excel, key=lambda f: f.fila_excel)

    lotes_detectados: list[CatalinasLoteDetectado] = []
    periodos_sin_lote: list[str] = []
    fechas_vistas: set[str] = set()
    for fila in filas_ordenadas:
        if fila.fecha in fechas_vistas:
            continue
        fechas_vistas.add(fila.fecha)
        periodo_excel = fila.fecha.replace("-", "")[:6]
        periodo_obj = periodo_oracle_override or periodo_excel
        lotes_mes = _lotes_validos_para_mes(periodo_obj, periodo_excel)
        if not lotes_mes:
            if periodo_obj not in periodos_sin_lote:
                periodos_sin_lote.append(periodo_obj)
            lotes_detectados.append(
                CatalinasLoteDetectado(fecha_excel=fila.fecha, periodo_haber=periodo_obj)
            )
        else:
            for lote in lotes_mes:
                lotes_detectados.append(
                    CatalinasLoteDetectado(
                        fecha_excel=fila.fecha,
                        idcobro=lote.idcobro,
                        periodo_haber=lote.periodo_haber,
                        fecha_recepcion=lote.fecha_recepcion,
                    )
                )

    resultados_parciales: list[Optional[CatalinasControlSimpleFilaResult]] = [None] * len(filas_ordenadas)

    # Pasadas 1A (exacto) y 1B (con tolerancia si esta activa) en el mismo periodo_haber
    pasadas_mismo = [0.0, tol_activa] if tol_activa > 0 else [0.0]
    for tol_pasada in pasadas_mismo:
        for idx, fila in enumerate(filas_ordenadas):
            if resultados_parciales[idx] is not None:
                continue
            importe_dec = _dec(fila.importe)
            periodo_excel = fila.fecha.replace("-", "")[:6]
            periodo_obj = periodo_oracle_override or periodo_excel
            for lote in _lotes_validos_para_mes(periodo_obj, periodo_excel):
                aplicados = _consumir_aplicado_mismo_periodo(
                    pool_aplicados[(lote.idcobro, fila.dni)],
                    importe_dec,
                    periodo_excel,
                    tolerancia_pct=tol_pasada,
                )
                if aplicados:
                    primero = aplicados[0]
                    periodos_cuota = sorted(
                        {_fmt_periodo(m.periodohaber_cuota) for m in aplicados if m.periodohaber_cuota}
                    )
                    det, imp_cerc, dif_val, pct_val = _armar_detalle_aplicado_mismo_periodo(
                        importe_dec, aplicados
                    )
                    resultados_parciales[idx] = CatalinasControlSimpleFilaResult(
                        fila_excel=fila.fila_excel,
                        fecha=fila.fecha,
                        dni=fila.dni,
                        nombre=fila.nombre,
                        importe=float(importe_dec),
                        estado="COBRADO",
                        cobrado_en_otro_periodo=False,
                        importe_cercano=imp_cerc,
                        diferencia_importe=dif_val,
                        diferencia_pct=pct_val,
                        idcobro=lote.idcobro,
                        periodo_haber_lote=lote.periodo_haber,
                        fecha_recepcion_lote=lote.fecha_recepcion or None,
                        idprestamo=primero.idprestamo,
                        cuota_periodo=" + ".join(periodos_cuota) if periodos_cuota else None,
                        numero_cuota=_formatear_numero_cuota(primero.idprestamo, aplicados, mapa_cuotas),
                        detalle_oracle=det,
                    )
                    break

    # Pasadas 2A (exacto) y 2B (con tolerancia) en periodos posteriores cuando haber_estricto=False
    periodos_posteriores_usados_set: set[str] = set()
    lotes_extra_ids: set[int] = {l.idcobro for l in lotes_detectados if l.idcobro is not None}

    if not haber_estricto:
        pasadas_post = [0.0, tol_activa] if tol_activa > 0 else [0.0]
        for tol_pasada in pasadas_post:
            for idx, fila in enumerate(filas_ordenadas):
                if resultados_parciales[idx] is not None:
                    continue
                importe_dec = _dec(fila.importe)
                periodo_excel = fila.fecha.replace("-", "")[:6]
                periodo_obj = periodo_oracle_override or periodo_excel
                lotes_mes = _lotes_validos_para_mes(periodo_obj, periodo_excel)
                lotes_post = [l for l in lotes_ordenados if l.periodo_haber > periodo_obj]
                aplicados_post, lote_post = _buscar_aplicado_en_posteriores(
                    lotes_post,
                    fila.dni,
                    importe_dec,
                    periodo_excel,
                    pool_aplicados,
                    cant_reg_lote,
                    mes_excel_sin_lote=not bool(lotes_mes),
                    tolerancia_pct=tol_pasada,
                )
                if aplicados_post and lote_post is not None:
                    mov_err_orig, _ = _buscar_error_en_lotes(
                        lotes_mes, fila.dni, importe_dec, pool_err_68, pool_err_m1
                    )
                    primero = aplicados_post[0]
                    periodos_cuota = sorted(
                        {_fmt_periodo(m.periodohaber_cuota) for m in aplicados_post if m.periodohaber_cuota}
                    )
                    periodos_posteriores_usados_set.add(lote_post.periodo_haber)
                    if lote_post.idcobro not in lotes_extra_ids:
                        lotes_extra_ids.add(lote_post.idcobro)
                        lotes_detectados.append(
                            CatalinasLoteDetectado(
                                fecha_excel=fila.fecha,
                                idcobro=lote_post.idcobro,
                                periodo_haber=lote_post.periodo_haber,
                                fecha_recepcion=lote_post.fecha_recepcion,
                            )
                        )
                    det, imp_cerc, dif_val, pct_val = _armar_detalle_otro_periodo(
                        lote_post, periodo_obj, bool(lotes_mes), mov_err_orig, importe_dec, aplicados_post
                    )
                    resultados_parciales[idx] = CatalinasControlSimpleFilaResult(
                        fila_excel=fila.fila_excel,
                        fecha=fila.fecha,
                        dni=fila.dni,
                        nombre=fila.nombre,
                        importe=float(importe_dec),
                        estado="COBRADO",
                        cobrado_en_otro_periodo=True,
                        importe_cercano=imp_cerc,
                        diferencia_importe=dif_val,
                        diferencia_pct=pct_val,
                        idcobro=lote_post.idcobro,
                        periodo_haber_lote=lote_post.periodo_haber,
                        fecha_recepcion_lote=lote_post.fecha_recepcion or None,
                        idprestamo=primero.idprestamo,
                        cuota_periodo=" + ".join(periodos_cuota) if periodos_cuota else None,
                        numero_cuota=_formatear_numero_cuota(primero.idprestamo, aplicados_post, mapa_cuotas),
                        detalle_oracle=det,
                    )

    # Pasada 3: filas que quedaron NO_COBRADO (+ clasificacion de margen flexible y cuota FIFO para CSV)
    cuotas_asignadas_csv: set[tuple[int, str]] = set()
    for idx, fila in enumerate(filas_ordenadas):
        if resultados_parciales[idx] is not None:
            continue
        importe_dec = _dec(fila.importe)
        periodo_excel = fila.fecha.replace("-", "")[:6]
        periodo_obj = periodo_oracle_override or periodo_excel
        lotes_mes = _lotes_validos_para_mes(periodo_obj, periodo_excel)
        mov_err, lote_err = _buscar_error_en_lotes(
            lotes_mes, fila.dni, importe_dec, pool_err_68, pool_err_m1
        )
        lote_ref = lote_err if lote_err is not None else (lotes_mes[0] if lotes_mes else None)
        err_literal = _formatear_error_cobrodetalle(mov_err, bool(lotes_mes), periodo_obj)
        idprest_res = mov_err.idprestamo if (mov_err and mov_err.idprestador == 68) else None
        cuota_res = (
            _fmt_periodo(mov_err.periodohaber_cuota)
            if (mov_err and mov_err.periodohaber_cuota)
            else None
        )
        subestado: Optional[SubestadoNoCobrado] = None
        imp_cerc: Optional[float] = None
        dif_val: Optional[float] = None
        pct_val: Optional[float] = None
        haber_csv: Optional[str] = None
        importe_csv: Optional[float] = None
        det_final = err_literal

        if usar_margen_flexible:
            (
                subestado,
                prest_sug,
                cuota_sug,
                imp_cerc,
                dif_val,
                pct_val,
                det_final,
            ) = _evaluar_margen_flexible_no_cobrado(
                importe_dec,
                periodo_obj,
                cuotas_impagas_por_dni.get(fila.dni, []),
                tol_activa,
                err_literal,
            )
            if idprest_res is None and prest_sug is not None:
                idprest_res = prest_sug
            if subestado in ("IMPORTE_EXACTO", "DENTRO_FLEXIBLE"):
                haber_csv, importe_csv = _asignar_cuota_fifo_csv(
                    idprest_res,
                    importe_dec,
                    tol_activa,
                    cuotas_impagas_por_prestamo,
                    cuotas_asignadas_csv,
                )
                if haber_csv is None and prest_sug is not None and prest_sug != idprest_res:
                    haber_csv, importe_csv = _asignar_cuota_fifo_csv(
                        prest_sug,
                        importe_dec,
                        tol_activa,
                        cuotas_impagas_por_prestamo,
                        cuotas_asignadas_csv,
                    )
                    if haber_csv is not None:
                        idprest_res = prest_sug
                if haber_csv is not None:
                    cuota_res = _fmt_periodo(haber_csv)
                else:
                    prest_diag = prest_sug if prest_sug is not None else idprest_res
                    cuota_diag, det_final = _motivo_sin_cuota_csv(
                        prest_diag,
                        cuotas_impagas_por_prestamo,
                        cuotas_asignadas_csv,
                        err_literal,
                    )
                    subestado = "ATENCION"
                    if prest_diag is not None:
                        idprest_res = prest_diag
                    if cuota_diag is not None:
                        cuota_res = cuota_diag
            if cuota_res is None and cuota_sug is not None:
                cuota_res = cuota_sug

        resultados_parciales[idx] = CatalinasControlSimpleFilaResult(
            fila_excel=fila.fila_excel,
            fecha=fila.fecha,
            dni=fila.dni,
            nombre=fila.nombre,
            importe=float(importe_dec),
            estado="NO_COBRADO",
            cobrado_en_otro_periodo=False,
            subestado_flexible=subestado,
            importe_cercano=imp_cerc,
            diferencia_importe=dif_val,
            diferencia_pct=pct_val,
            idcobro=lote_ref.idcobro if lote_ref else None,
            periodo_haber_lote=lote_ref.periodo_haber if lote_ref else periodo_obj,
            fecha_recepcion_lote=lote_ref.fecha_recepcion if (lote_ref and lote_ref.fecha_recepcion) else None,
            idprestamo=idprest_res,
            cuota_periodo=cuota_res,
            haber_imputacion_csv=haber_csv,
            importe_imputacion_csv=importe_csv,
            detalle_oracle=det_final,
        )

    resultados = [r for r in resultados_parciales if r is not None]
    tot_excel = sum((_dec(r.importe) for r in resultados), CERO)
    tot_cob_mismo = sum(
        (_dec(r.importe) for r in resultados if r.estado == "COBRADO" and not r.cobrado_en_otro_periodo),
        CERO,
    )
    tot_cob_otro = sum(
        (_dec(r.importe) for r in resultados if r.estado == "COBRADO" and r.cobrado_en_otro_periodo),
        CERO,
    )
    tot_no_cob = sum((_dec(r.importe) for r in resultados if r.estado == "NO_COBRADO"), CERO)
    tot_exacto = sum(
        (_dec(r.importe) for r in resultados if r.subestado_flexible == "IMPORTE_EXACTO"), CERO
    )
    tot_flex = sum(
        (_dec(r.importe) for r in resultados if r.subestado_flexible == "DENTRO_FLEXIBLE"), CERO
    )
    tot_atencion = sum(
        (_dec(r.importe) for r in resultados if r.subestado_flexible == "ATENCION"), CERO
    )

    cnt_cob_mismo = sum(1 for r in resultados if r.estado == "COBRADO" and not r.cobrado_en_otro_periodo)
    cnt_cob_otro = sum(1 for r in resultados if r.estado == "COBRADO" and r.cobrado_en_otro_periodo)
    cnt_no_cob = sum(1 for r in resultados if r.estado == "NO_COBRADO")
    cnt_exacto = sum(1 for r in resultados if r.subestado_flexible == "IMPORTE_EXACTO")
    cnt_flex = sum(1 for r in resultados if r.subestado_flexible == "DENTRO_FLEXIBLE")
    cnt_atencion = sum(1 for r in resultados if r.subestado_flexible == "ATENCION")

    archivo = filas_ordenadas[0].archivo if filas_ordenadas else ""
    resumen = CatalinasControlSimpleResumen(
        archivo=archivo,
        total_filas=len(resultados),
        total_importe_excel=float(tot_excel),
        cobrados=cnt_cob_mismo + cnt_cob_otro,
        importe_cobrados=float(tot_cob_mismo + tot_cob_otro),
        cobrados_mismo_periodo=cnt_cob_mismo,
        importe_cobrados_mismo_periodo=float(tot_cob_mismo),
        cobrados_otro_periodo=cnt_cob_otro,
        importe_cobrados_otro_periodo=float(tot_cob_otro),
        no_cobrados=cnt_no_cob,
        importe_no_cobrados=float(tot_no_cob),
        no_cobrados_importe_exacto=cnt_exacto,
        importe_no_cobrados_importe_exacto=float(tot_exacto),
        no_cobrados_dentro_flexible=cnt_flex,
        importe_no_cobrados_dentro_flexible=float(tot_flex),
        no_cobrados_atencion=cnt_atencion,
        importe_no_cobrados_atencion=float(tot_atencion),
    )

    return CatalinasControlSimpleResponse(
        haber_estricto=haber_estricto,
        usar_margen_flexible=usar_margen_flexible,
        tolerancia_pct=tol_activa,
        lotes_detectados=lotes_detectados,
        periodos_sin_lote=periodos_sin_lote,
        periodos_posteriores_usados=sorted(periodos_posteriores_usados_set),
        resumen=resumen,
        filas=resultados,
    )


class CatalinasControlSimpleService:
    """Ejecuta el Reporte 04 en modo solo lectura contra prestaprod.cobro / cobrodetalle / prestamocuotas."""

    def controlar_excel(
        self, req: CatalinasControlSimpleRequest
    ) -> CatalinasControlSimpleResponse:
        try:
            dnis = sorted({fila.dni for fila in req.filas})
            periodos_con_lote = _cargar_periodos_con_lote()
            if req.haber_estricto:
                if req.periodo_oracle_override:
                    fechas_busqueda = [
                        f"{req.periodo_oracle_override[:4]}-{req.periodo_oracle_override[4:6]}-01"
                    ]
                else:
                    fechas_busqueda = sorted({fila.fecha for fila in req.filas})
                lotes_oracle, max_cuotas_lote, cant_registros_lote = _cargar_lotes_por_periodos_meta(
                    fechas_busqueda
                )
            else:
                periodo_min = req.periodo_oracle_override or min(
                    fila.fecha.replace("-", "")[:6] for fila in req.filas
                )
                lotes_oracle, max_cuotas_lote, cant_registros_lote = _cargar_lotes_desde_periodo(
                    periodo_min
                )

            idcobros = sorted({lote.idcobro for lote in lotes_oracle})
            cobros_oracle = _cargar_cobros_detalle_en_lotes(idcobros, dnis)
            cuotas_oracle = _cargar_cuotas_mv_por_dnis(dnis) if req.usar_margen_flexible else None
            prestamos_aplicados = sorted(
                {
                    m.idprestamo
                    for m in cobros_oracle
                    if m.idprestador == 68 and m.idestadocobro == 2 and m.idprestamo is not None
                }
            )
            mapa_cuotas = _cargar_mapa_cuotas_por_prestamos(prestamos_aplicados)

            return evaluar_control_simple_catalinas(
                filas_excel=req.filas,
                lotes_oracle=lotes_oracle,
                cobros_oracle=cobros_oracle,
                periodo_oracle_override=req.periodo_oracle_override,
                haber_estricto=req.haber_estricto,
                usar_margen_flexible=req.usar_margen_flexible,
                tolerancia_pct=req.tolerancia_pct,
                cuotas_oracle=cuotas_oracle,
                max_cuota_por_lote=max_cuotas_lote,
                periodos_con_lote_oracle=periodos_con_lote,
                cant_registros_por_lote=cant_registros_lote,
                mapa_cuotas_oracle=mapa_cuotas,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
