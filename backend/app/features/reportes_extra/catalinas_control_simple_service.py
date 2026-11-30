"""Servicio modular solo lectura para Reporte 04: Control Simple Excel Catalinas (Cobrado / No cobrado)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from typing import Literal, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    EPSILON,
    LoteOracleInfo,
    _consumir_aplicado,
    _consumir_no_aplicado,
    _fmt_periodo,
)
from app.features.reportes_extra.catalinas_conciliacion_service import (
    ORACLE_IN_CHUNK_SIZE,
    _cargar_cobros_detalle,
    _cargar_lotes_oracle,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasExcelFilaInput,
    CatalinasLoteDetectado,
    _normalizar_periodo_opcional,
)
from app.integrations.oracle_client import oracle_client

CERO = Decimal("0.00")

EstadoControlSimple = Literal["COBRADO", "NO_COBRADO"]

SQL_LOTES_DESDE_PERIODO = """
SELECT
  c.idcobro,
  c.periodo_haber,
  TO_CHAR(c.fecharecepcion, 'YYYY-MM-DD') AS fecha_recepcion
FROM prestaprod.cobro c
WHERE c.idcanal = 12
  AND c.idtipocobro IN (1, 5)
  AND c.periodo_haber IS NOT NULL
  AND c.periodo_haber >= :periodo_desde
ORDER BY c.periodo_haber, c.fecharecepcion, c.idcobro
""".strip()


def _dec(valor: float | int | Decimal) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_fecha_ar(fecha_iso: Optional[str]) -> str:
    if not fecha_iso:
        return ""
    partes = fecha_iso.split("-")
    return f"{partes[2]}/{partes[1]}/{partes[0]}" if len(partes) == 3 else fecha_iso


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

    @field_validator("periodo_oracle_override", mode="before")
    @classmethod
    def validar_periodo_override(cls, value: Optional[str]) -> Optional[str]:
        return _normalizar_periodo_opcional(value, "periodo_oracle_override")


class CatalinasControlSimpleFilaResult(BaseModel):
    """Resultado binario fila por fila (Cobrado / No cobrado) con el error literal de cobrodetalle."""

    fila_excel: int
    fecha: str
    dni: str
    nombre: Optional[str] = None
    importe: float
    estado: EstadoControlSimple
    cobrado_en_otro_periodo: bool = False
    idcobro: Optional[int] = None
    periodo_haber_lote: Optional[str] = None
    fecha_recepcion_lote: Optional[str] = None
    idprestamo: Optional[int] = None
    cuota_periodo: Optional[str] = None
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


class CatalinasControlSimpleResponse(BaseModel):
    """Respuesta completa del Reporte 04."""

    haber_estricto: bool = False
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
    if mov.detalle_error:
        return f"{prefijo}: {mov.detalle_error}"
    return prefijo


def _consumir_aplicado_por_cuota(
    pool: list[CobroDetalleOracle],
    importe: Decimal,
    periodo_cuota: str,
) -> list[CobroDetalleOracle]:
    """Consume un cobro aplicado cuyo periodohaber de cuota coincide exactamente con el mes del Excel."""
    for idx, mov in enumerate(pool):
        if mov.periodohaber_cuota == periodo_cuota and abs(mov.importe - importe) <= EPSILON:
            return [pool.pop(idx)]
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
    periodo_obj: str,
    pool_aplicados: dict[tuple[int, str], list[CobroDetalleOracle]],
) -> tuple[list[CobroDetalleOracle], Optional[LoteOracleInfo]]:
    """Prioriza lotes posteriores cuya cuota aplicada sea del mes buscado; si no, el lote mas cercano."""
    for lote in lotes_posteriores:
        consumidos = _consumir_aplicado_por_cuota(
            pool_aplicados[(lote.idcobro, dni)], importe, periodo_obj
        )
        if consumidos:
            return consumidos, lote
    for lote in lotes_posteriores:
        consumidos = _consumir_aplicado(pool_aplicados[(lote.idcobro, dni)], importe)
        if consumidos:
            return consumidos, lote
    return [], None


def _armar_detalle_otro_periodo(
    lote: LoteOracleInfo,
    periodo_obj: str,
    tiene_lote_orig: bool,
    mov_err_orig: Optional[CobroDetalleOracle],
) -> str:
    fecha_txt = f" · {_fmt_fecha_ar(lote.fecha_recepcion)}" if lote.fecha_recepcion else ""
    base = f"APLICADO en haber {_fmt_periodo(lote.periodo_haber)} (lote #{lote.idcobro}{fecha_txt})"
    if not tiene_lote_orig:
        return f"{base} — Sin lote en {_fmt_periodo(periodo_obj)}"
    if mov_err_orig is not None:
        err_orig = _formatear_error_cobrodetalle(mov_err_orig, True, periodo_obj)
        return f"{base} — En {_fmt_periodo(periodo_obj)}: {err_orig}"
    return f"{base} — No figuraba en {_fmt_periodo(periodo_obj)}"


def _cargar_lotes_desde_periodo(periodo_desde: str) -> list[LoteOracleInfo]:
    _, rows = oracle_client.ejecutar_consulta(
        SQL_LOTES_DESDE_PERIODO, {"periodo_desde": periodo_desde}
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
) -> CatalinasControlSimpleResponse:
    """Cruza 1 a 1 cada fila del Excel contra cobrodetalle; en modo flexible busca tambien en posteriores."""
    lotes_por_periodo: dict[str, list[LoteOracleInfo]] = defaultdict(list)
    lotes_ordenados: list[LoteOracleInfo] = []
    for lote in lotes_oracle:
        if lote.periodo_haber:
            lotes_por_periodo[lote.periodo_haber].append(lote)
            lotes_ordenados.append(lote)
    for lista in lotes_por_periodo.values():
        lista.sort(key=lambda item: item.idcobro)
    lotes_ordenados.sort(key=lambda item: (item.periodo_haber, item.idcobro))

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

    filas_ordenadas = sorted(filas_excel, key=lambda f: f.fila_excel)

    lotes_detectados: list[CatalinasLoteDetectado] = []
    periodos_sin_lote: list[str] = []
    fechas_vistas: set[str] = set()
    for fila in filas_ordenadas:
        if fila.fecha in fechas_vistas:
            continue
        fechas_vistas.add(fila.fecha)
        periodo_obj = periodo_oracle_override or fila.fecha.replace("-", "")[:6]
        lotes_mes = lotes_por_periodo.get(periodo_obj, [])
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

    # Pasada 1: empareja primero todos los APLICADO del mismo periodo_haber (evita que filas anteriores roben pagos)
    resultados_parciales: list[Optional[CatalinasControlSimpleFilaResult]] = [None] * len(filas_ordenadas)
    for idx, fila in enumerate(filas_ordenadas):
        importe_dec = _dec(fila.importe)
        periodo_obj = periodo_oracle_override or fila.fecha.replace("-", "")[:6]
        lotes_mes = lotes_por_periodo.get(periodo_obj, [])

        for lote in lotes_mes:
            aplicados = _consumir_aplicado(pool_aplicados[(lote.idcobro, fila.dni)], importe_dec)
            if aplicados:
                primero = aplicados[0]
                periodos_cuota = sorted(
                    {_fmt_periodo(m.periodohaber_cuota) for m in aplicados if m.periodohaber_cuota}
                )
                resultados_parciales[idx] = CatalinasControlSimpleFilaResult(
                    fila_excel=fila.fila_excel,
                    fecha=fila.fecha,
                    dni=fila.dni,
                    nombre=fila.nombre,
                    importe=float(importe_dec),
                    estado="COBRADO",
                    cobrado_en_otro_periodo=False,
                    idcobro=lote.idcobro,
                    periodo_haber_lote=lote.periodo_haber,
                    fecha_recepcion_lote=lote.fecha_recepcion or None,
                    idprestamo=primero.idprestamo,
                    cuota_periodo=" + ".join(periodos_cuota) if periodos_cuota else None,
                    detalle_oracle="APLICADO",
                )
                break

    # Pasada 2: para filas sin match en su periodo, busca en posteriores (si no es estricto) o clasifica NO_COBRADO
    periodos_posteriores_usados_set: set[str] = set()
    lotes_extra_ids: set[int] = {l.idcobro for l in lotes_detectados if l.idcobro is not None}

    for idx, fila in enumerate(filas_ordenadas):
        if resultados_parciales[idx] is not None:
            continue
        importe_dec = _dec(fila.importe)
        periodo_obj = periodo_oracle_override or fila.fecha.replace("-", "")[:6]
        lotes_mes = lotes_por_periodo.get(periodo_obj, [])

        if not haber_estricto:
            lotes_post = [l for l in lotes_ordenados if l.periodo_haber > periodo_obj]
            aplicados_post, lote_post = _buscar_aplicado_en_posteriores(
                lotes_post, fila.dni, importe_dec, periodo_obj, pool_aplicados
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
                resultados_parciales[idx] = CatalinasControlSimpleFilaResult(
                    fila_excel=fila.fila_excel,
                    fecha=fila.fecha,
                    dni=fila.dni,
                    nombre=fila.nombre,
                    importe=float(importe_dec),
                    estado="COBRADO",
                    cobrado_en_otro_periodo=True,
                    idcobro=lote_post.idcobro,
                    periodo_haber_lote=lote_post.periodo_haber,
                    fecha_recepcion_lote=lote_post.fecha_recepcion or None,
                    idprestamo=primero.idprestamo,
                    cuota_periodo=" + ".join(periodos_cuota) if periodos_cuota else None,
                    detalle_oracle=_armar_detalle_otro_periodo(
                        lote_post, periodo_obj, bool(lotes_mes), mov_err_orig
                    ),
                )
                continue

        mov_err, lote_err = _buscar_error_en_lotes(
            lotes_mes, fila.dni, importe_dec, pool_err_68, pool_err_m1
        )
        lote_ref = lote_err if lote_err is not None else (lotes_mes[0] if lotes_mes else None)
        resultados_parciales[idx] = CatalinasControlSimpleFilaResult(
            fila_excel=fila.fila_excel,
            fecha=fila.fecha,
            dni=fila.dni,
            nombre=fila.nombre,
            importe=float(importe_dec),
            estado="NO_COBRADO",
            cobrado_en_otro_periodo=False,
            idcobro=lote_ref.idcobro if lote_ref else None,
            periodo_haber_lote=lote_ref.periodo_haber if lote_ref else periodo_obj,
            fecha_recepcion_lote=lote_ref.fecha_recepcion if (lote_ref and lote_ref.fecha_recepcion) else None,
            idprestamo=mov_err.idprestamo if (mov_err and mov_err.idprestador == 68) else None,
            cuota_periodo=_fmt_periodo(mov_err.periodohaber_cuota) if (mov_err and mov_err.periodohaber_cuota) else None,
            detalle_oracle=_formatear_error_cobrodetalle(mov_err, bool(lotes_mes), periodo_obj),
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
    cnt_cob_mismo = sum(1 for r in resultados if r.estado == "COBRADO" and not r.cobrado_en_otro_periodo)
    cnt_cob_otro = sum(1 for r in resultados if r.estado == "COBRADO" and r.cobrado_en_otro_periodo)
    cnt_no_cob = sum(1 for r in resultados if r.estado == "NO_COBRADO")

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
    )

    return CatalinasControlSimpleResponse(
        haber_estricto=haber_estricto,
        lotes_detectados=lotes_detectados,
        periodos_sin_lote=periodos_sin_lote,
        periodos_posteriores_usados=sorted(periodos_posteriores_usados_set),
        resumen=resumen,
        filas=resultados,
    )


class CatalinasControlSimpleService:
    """Ejecuta el Reporte 04 en modo solo lectura contra prestaprod.cobro / cobrodetalle."""

    def controlar_excel(
        self, req: CatalinasControlSimpleRequest
    ) -> CatalinasControlSimpleResponse:
        try:
            dnis = sorted({fila.dni for fila in req.filas})
            if req.haber_estricto:
                if req.periodo_oracle_override:
                    fechas_busqueda = [
                        f"{req.periodo_oracle_override[:4]}-{req.periodo_oracle_override[4:6]}-01"
                    ]
                else:
                    fechas_busqueda = sorted({fila.fecha for fila in req.filas})
                lotes_oracle = _cargar_lotes_oracle(fechas_busqueda, 0)
            else:
                periodo_min = req.periodo_oracle_override or min(
                    fila.fecha.replace("-", "")[:6] for fila in req.filas
                )
                lotes_oracle = _cargar_lotes_desde_periodo(periodo_min)

            idcobros = sorted({lote.idcobro for lote in lotes_oracle})
            cobros_oracle = _cargar_cobros_detalle_en_lotes(idcobros, dnis)

            return evaluar_control_simple_catalinas(
                filas_excel=req.filas,
                lotes_oracle=lotes_oracle,
                cobros_oracle=cobros_oracle,
                periodo_oracle_override=req.periodo_oracle_override,
                haber_estricto=req.haber_estricto,
            )
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc
