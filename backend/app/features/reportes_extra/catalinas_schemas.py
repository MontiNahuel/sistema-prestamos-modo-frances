"""Esquemas Pydantic dedicados para Reportes Extra Catalinas 02 (Cartera MV) y 03 (Conciliacion Excel)."""

import re
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from app.features.reportes_extra.schemas import DNI_TOKEN_RE, PERIODO_RE

FECHA_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DiagnosticoCartera = Literal[
    "AL_DIA",
    "ERROR_IMPUTABLE",
    "POSIBLE_SOBRANTE",
    "MORA_SIN_ERRORES",
]

EstadoCuotaMv = Literal["SALDADA", "PAGO_PARCIAL", "IMPAGA"]

CategoriaConciliacion = Literal[
    "IMPUTADO_ORACLE",
    "FALTA_IMPUTAR",
    "SOBRANTE_SALDADO",
    "SOBRANTE_SIMULACION",
    "SIN_PRESTAMO",
]


def _normalizar_lista_dnis(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    limpio = str(value).strip()
    if not limpio:
        return None
    tokens = [token.strip() for token in re.split(r"[\s,;]+", limpio) if token.strip()]
    if not tokens:
        return None
    for token in tokens:
        if not DNI_TOKEN_RE.match(token):
            raise ValueError(
                f"DNI invalido '{token}'. Ingrese DNIs numericos de 6 a 10 digitos separados por coma."
            )
    normalizado = ",".join(dict.fromkeys(tokens))
    if len(normalizado) > 4000:
        raise ValueError("La lista de DNIs excede el maximo permitido de 4000 caracteres.")
    return normalizado


def _normalizar_periodo_opcional(value: Optional[str], campo: str) -> Optional[str]:
    if value is None:
        return None
    limpio = str(value).strip().replace("-", "")
    if not limpio:
        return None
    if not PERIODO_RE.match(limpio):
        raise ValueError(f"{campo} debe tener formato AAAAMM valido (ej: 202605).")
    return limpio


# ---------------------------------------------------------------------------
# Reporte 02: Cartera y Cuotas Catalinas (MV_PRESTAMOS_MORA_COMPLETA + Cobros)
# ---------------------------------------------------------------------------


class CatalinasCarteraRequest(BaseModel):
    """Filtros para el reporte de estado de cartera y cuotas Catalinas."""

    dnis: Optional[str] = Field(
        default=None,
        description="Lista opcional de DNIs separados por coma",
    )
    idprestamo: Optional[int] = Field(
        default=None,
        ge=1,
        description="Filtro opcional por ID de prestamo exacto",
    )
    periodo_desde: Optional[str] = Field(
        default=None,
        description="Periodo haber inicial opcional (AAAAMM) para filtrar cuotas",
    )
    periodo_hasta: Optional[str] = Field(
        default=None,
        description="Periodo haber final opcional (AAAAMM) para filtrar cuotas",
    )
    solo_con_novedades: bool = Field(
        default=True,
        description="Si es True, prioriza prestamos/cuotas con saldo impago o errores de cobro",
    )

    @field_validator("dnis", mode="before")
    @classmethod
    def validar_dnis(cls, value: Optional[str]) -> Optional[str]:
        return _normalizar_lista_dnis(value)

    @field_validator("periodo_desde", mode="before")
    @classmethod
    def validar_periodo_desde(cls, value: Optional[str]) -> Optional[str]:
        return _normalizar_periodo_opcional(value, "periodo_desde")

    @field_validator("periodo_hasta", mode="before")
    @classmethod
    def validar_periodo_hasta(cls, value: Optional[str]) -> Optional[str]:
        return _normalizar_periodo_opcional(value, "periodo_hasta")

    @model_validator(mode="after")
    def validar_rango(self) -> "CatalinasCarteraRequest":
        if self.periodo_desde and self.periodo_hasta and self.periodo_hasta < self.periodo_desde:
            raise ValueError("periodo_hasta no puede ser anterior a periodo_desde.")
        return self


class CatalinasCarteraPrestamoItem(BaseModel):
    """Resumen por prestamo cruzando prestamocuotas contra cobrodetalle."""

    dni: str
    nombre_persona: Optional[str] = None
    idprestamo: int
    estado_prestamo: str
    importe_cuota: float
    plazo: int
    cuotas_totales: int
    cuotas_saldadas: int
    cuotas_parciales: int
    cuotas_impagas: int
    saldo_total: float = 0.0
    saldo_impago_mv: float
    total_aplicado: float
    total_error_68: float
    total_sin_aplicar: float
    total_error_menos_uno: float
    cantidad_errores: int
    diagnostico: DiagnosticoCartera


class CatalinasCarteraCuotaItem(BaseModel):
    """Detalle cuota por cuota de prestamocuotas cruzada contra movimientos de cobrodetalle."""

    dni: str
    nombre_persona: Optional[str] = None
    idprestamo: int
    estado_prestamo: str
    idcuota: int
    plazo: int = 0
    periodo_haber: str
    fecha_vto: Optional[str] = None
    importe_cuota: float
    saldo_cuota: float
    estado_cuota: EstadoCuotaMv
    cant_cobros_aplicados: int
    importe_aplicado: float
    ultimo_idcobro: Optional[int] = None
    ultima_fecha_cobro: Optional[str] = None
    ultimo_tipo_cobro: Optional[str] = None
    cant_errores: int
    importe_errores: float
    detalle_error: Optional[str] = None


class CatalinasCarteraResumen(BaseModel):
    """Indicadores agregados de la cartera Catalinas."""

    total_prestamos: int
    prestamos_con_saldo: int
    prestamos_error_imputable: int
    prestamos_posible_sobrante: int
    prestamos_al_dia: int
    total_cuotas_mostradas: int
    saldo_total_cartera: float = 0.0
    total_cuotas_plazo: int = 0
    total_cuotas_saldadas: int = 0
    total_cuotas_parciales: int = 0
    total_cuotas_impagas: int = 0
    saldo_impago_mv_total: float
    total_aplicado_cobros: float
    errores_imputables_monto: float
    posible_sobrante_monto: float


class CatalinasCarteraResponse(BaseModel):
    """Respuesta completa del Reporte 02 (Cartera y Cuotas Catalinas)."""

    mv_ultima_actualizacion: Optional[str] = None
    parametros: CatalinasCarteraRequest
    resumen: CatalinasCarteraResumen
    prestamos: list[CatalinasCarteraPrestamoItem]
    cuotas: list[CatalinasCarteraCuotaItem]


# ---------------------------------------------------------------------------
# Reporte 03: Conciliacion y Simulador de Reconstruccion Excel vs. Oracle
# ---------------------------------------------------------------------------


class CatalinasExcelFilaInput(BaseModel):
    """Fila individual extraida de un Excel/CSV de rendicion Catalinas (sin deduplicar)."""

    archivo: str = Field(..., min_length=1, max_length=200)
    fila_excel: int = Field(..., ge=1)
    dni: str = Field(..., min_length=6, max_length=12)
    nombre: Optional[str] = Field(default=None, max_length=200)
    importe: float = Field(..., gt=0)
    fecha: str = Field(..., description="Fecha de rendicion en formato YYYY-MM-DD")
    prestador: Optional[str] = Field(default=None, max_length=120)

    @field_validator("dni", mode="before")
    @classmethod
    def validar_dni(cls, value: object) -> str:
        limpio = re.sub(r"\D+", "", str(value or ""))
        if not DNI_TOKEN_RE.match(limpio):
            raise ValueError(f"DNI invalido en fila de Excel: '{value}'.")
        return limpio

    @field_validator("fecha", mode="before")
    @classmethod
    def validar_fecha(cls, value: object) -> str:
        limpio = str(value or "").strip()
        if not FECHA_ISO_RE.match(limpio):
            raise ValueError(f"Fecha invalida '{value}'. Debe tener formato YYYY-MM-DD.")
        return limpio

    @field_validator("importe", mode="before")
    @classmethod
    def redondear_importe(cls, value: object) -> float:
        try:
            numero = round(float(value), 2)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Importe invalido en fila de Excel: '{value}'.") from exc
        if numero <= 0:
            raise ValueError("El importe de cada fila debe ser mayor a 0.")
        return numero


class CatalinasConciliacionRequest(BaseModel):
    """Solicitud para conciliar y simular imputacion virtual sobre filas de Excel."""

    filas: list[CatalinasExcelFilaInput] = Field(..., min_length=1, max_length=15000)
    tolerancia_pct: float = Field(default=0.0, ge=0.0, le=1.0)
    margen_dias_lote: int = Field(default=3, ge=0, le=31)


class CatalinasLoteDetectado(BaseModel):
    """Mapeo detectado entre una fecha del Excel y un lote cobro de Oracle."""

    fecha_excel: str
    idcobro: Optional[int] = None
    periodo_haber: Optional[str] = None
    fecha_recepcion: Optional[str] = None
    diferencia_dias: Optional[int] = None


class CatalinasConciliacionFilaResult(BaseModel):
    """Resultado fila por fila de la conciliacion y simulacion virtual."""

    archivo: str
    fila_excel: int
    dni: str
    nombre: Optional[str] = None
    importe: float
    fecha: str
    prestador: Optional[str] = None
    categoria: CategoriaConciliacion
    idcobro: Optional[int] = None
    periodo_haber_lote: Optional[str] = None
    estado_cobrodetalle: str
    idprestamo: Optional[int] = None
    estado_prestamo_mv: Optional[str] = None
    cuota_asignada_periodo: Optional[str] = None
    cuotas_cubiertas: int = 0
    importe_absorbido_deuda: float = 0.0
    importe_sobrante: float = 0.0
    saldo_restante_prestamo_post: Optional[float] = None
    observacion: str


class CatalinasPrestamoReconstruido(BaseModel):
    """Estado antes/despues de la simulacion virtual por prestamo de los DNIs cargados."""

    dni: str
    nombre_persona: Optional[str] = None
    idprestamo: int
    estado_prestamo_mv: str
    importe_cuota: float
    cuotas_impagas_inicial: int
    saldo_mv_inicial: float
    filas_imputadas_oracle: int
    importe_imputado_oracle: float
    filas_simuladas: int
    importe_simulado: float
    cuotas_impagas_residual: int
    saldo_mv_residual: float
    filas_sobrante: int
    importe_sobrante: float


class CatalinasConciliacionResumen(BaseModel):
    """Resumen contable cuadrado al centavo contra el total del Excel y saldo real."""

    total_filas: int
    total_importe_excel: float
    imputadas_oracle: int
    importe_imputado_oracle: float
    falta_imputar_deuda: int
    importe_falta_imputar_deuda: float
    sobrante_saldado: int
    importe_sobrante_saldado: float
    sobrante_post_simulacion: int
    importe_sobrante_post_simulacion: float
    sin_prestamo: int
    importe_sin_prestamo: float
    saldo_mv_inicial_dnis: float
    saldo_mv_residual_dnis: float


class CatalinasConciliacionResponse(BaseModel):
    """Respuesta completa del Reporte 03 (Conciliacion + Simulador Excel Catalinas)."""

    mv_ultima_actualizacion: Optional[str] = None
    lotes_detectados: list[CatalinasLoteDetectado]
    resumen: CatalinasConciliacionResumen
    filas: list[CatalinasConciliacionFilaResult]
    prestamos_reconstruidos: list[CatalinasPrestamoReconstruido]
