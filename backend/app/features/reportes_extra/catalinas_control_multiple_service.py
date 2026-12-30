"""Servicio solo lectura para Reporte 08: Control Multiple Excel Catalinas.

Controla varios Excel en una sola corrida para que un mismo pago o cuota no se use dos veces.
El calculo es el del Reporte 04; aca solo se ordenan las filas y se separa que se puede imputar.
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Callable, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from app.features.reportes_extra.catalinas_conciliacion_engine import CuotaMvOracle
from app.features.reportes_extra.catalinas_conciliacion_service import _cargar_cuotas_mv_por_dnis
from app.features.reportes_extra.catalinas_control_simple_service import (
    CERO,
    CatalinasControlSimpleFilaResult,
    CatalinasControlSimpleRequest,
    CatalinasControlSimpleResponse,
    CatalinasControlSimpleService,
    _dec,
)
from app.features.reportes_extra.catalinas_cuotas_partidas import (
    TipoAvisoPartes,
    detectar_cuotas_partidas,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasExcelFilaInput,
    CatalinasLoteDetectado,
)

GrupoControlMultiple = Literal["COBRADO", "IMPUTABLE", "REVISAR"]


class CatalinasControlMultipleRequest(BaseModel):
    """Filas de uno o varios Excel. `archivo` + `fila_excel` identifican cada fila."""

    filas: list[CatalinasExcelFilaInput] = Field(..., min_length=1, max_length=15000)
    haber_estricto: bool = Field(
        default=False,
        description="True: solo compara contra el haber de cada fila. False: busca tambien en posteriores.",
    )
    tolerancia_pct: float = Field(default=0.05, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validar_filas_unicas(self) -> "CatalinasControlMultipleRequest":
        if len({(f.archivo, f.fila_excel) for f in self.filas}) != len(self.filas):
            raise ValueError("Hay filas repetidas para un mismo archivo. Quite el archivo duplicado.")
        return self


class AvisoPartes(BaseModel):
    """Aviso para el operador. No cambia el grupo de la fila ni lo que entra al CSV."""

    tipo: TipoAvisoPartes
    texto: str
    idprestamo: int
    importe_cuota: float
    numero_grupo: Optional[int] = None
    cuota_disponible: Optional[str] = None
    falta: float = 0.0


class CatalinasControlMultipleFilaResult(CatalinasControlSimpleFilaResult):
    """Fila del control con su archivo de origen y el grupo de accion."""

    archivo: str
    grupo: GrupoControlMultiple
    posible_reenvio: bool = False
    aviso: Optional[AvisoPartes] = None


class TotalGrupo(BaseModel):
    cantidad: int = 0
    importe: float = 0.0


class TotalImputable(TotalGrupo):
    importe_csv: float = 0.0


class ResumenControlMultiple(BaseModel):
    """Totales de un archivo, o de todos cuando `archivo` esta vacio."""

    archivo: str = ""
    haberes: list[str]
    total: TotalGrupo
    cobrado: TotalGrupo
    cobrado_otro_periodo: TotalGrupo
    imputable_exacto: TotalImputable
    imputable_flexible: TotalImputable
    revisar: TotalGrupo


class CatalinasControlMultipleResponse(BaseModel):
    haber_estricto: bool
    tolerancia_pct: float
    lotes_detectados: list[CatalinasLoteDetectado]
    periodos_sin_lote: list[str]
    resumen: ResumenControlMultiple
    archivos: list[ResumenControlMultiple]
    filas: list[CatalinasControlMultipleFilaResult]


def ordenar_filas_control_multiple(
    filas: list[CatalinasExcelFilaInput],
) -> list[CatalinasExcelFilaInput]:
    """Ordena por haber de la fila. Con un solo archivo respeta su orden, igual que el Reporte 04."""
    if len({f.archivo for f in filas}) == 1:
        return sorted(filas, key=lambda f: f.fila_excel)
    return sorted(filas, key=lambda f: (f.fecha[:7], f.archivo, f.fila_excel))


def _totalizar(
    filas: list[CatalinasControlMultipleFilaResult], archivo: str = ""
) -> ResumenControlMultiple:
    def suma(items: list[CatalinasControlMultipleFilaResult]) -> dict[str, float]:
        return {
            "cantidad": len(items),
            "importe": float(sum((_dec(f.importe) for f in items), CERO)),
        }

    def imputable(subestado: str) -> TotalImputable:
        items = [f for f in filas if f.grupo == "IMPUTABLE" and f.subestado_flexible == subestado]
        total_csv: Decimal = sum((_dec(f.importe_imputacion_csv or 0) for f in items), CERO)
        return TotalImputable(**suma(items), importe_csv=float(total_csv))

    cobradas = [f for f in filas if f.grupo == "COBRADO"]
    return ResumenControlMultiple(
        archivo=archivo,
        haberes=sorted({f.fecha[:7] for f in filas}),
        total=TotalGrupo(**suma(filas)),
        cobrado=TotalGrupo(**suma(cobradas)),
        cobrado_otro_periodo=TotalGrupo(**suma([f for f in cobradas if f.cobrado_en_otro_periodo])),
        imputable_exacto=imputable("IMPORTE_EXACTO"),
        imputable_flexible=imputable("DENTRO_FLEXIBLE"),
        revisar=TotalGrupo(**suma([f for f in filas if f.grupo == "REVISAR"])),
    )


def agrupar_control_multiple(
    filas_ordenadas: list[CatalinasExcelFilaInput],
    control: CatalinasControlSimpleResponse,
    cargar_cuotas: Callable[[list[str]], list[CuotaMvOracle]],
) -> CatalinasControlMultipleResponse:
    """Devuelve a cada resultado su archivo y fila original, y separa imputable de revisar."""
    archivos_por_clave: dict[tuple[str, Decimal, str], set[str]] = defaultdict(set)
    for f in filas_ordenadas:
        archivos_por_clave[(f.dni, _dec(f.importe), f.fecha[:7])].add(f.archivo)

    resultados: list[CatalinasControlMultipleFilaResult] = []
    for res in control.filas:
        origen = filas_ordenadas[res.fila_excel - 1]
        datos = res.model_dump()
        datos.update(archivo=origen.archivo, fila_excel=origen.fila_excel)
        grupo: GrupoControlMultiple = "REVISAR"
        if res.estado == "COBRADO":
            grupo = "COBRADO"
        elif res.haber_imputacion_csv is not None and res.importe_imputacion_csv is not None:
            grupo = "IMPUTABLE"
            otros = archivos_por_clave[(origen.dni, _dec(origen.importe), origen.fecha[:7])] - {
                origen.archivo
            }
            if otros:
                # Puede ser el mismo pago informado dos veces: no se imputa sin que alguien lo mire.
                grupo = "REVISAR"
                datos.update(
                    subestado_flexible="ATENCION",
                    haber_imputacion_csv=None,
                    importe_imputacion_csv=None,
                    posible_reenvio=True,
                    detalle_oracle=(
                        "Posible reenvío: misma persona, importe y mes también en "
                        f"{', '.join(sorted(otros))} — {res.detalle_oracle}"
                    ),
                )
        resultados.append(CatalinasControlMultipleFilaResult(**datos, grupo=grupo))

    avisos = detectar_cuotas_partidas(resultados, cargar_cuotas(sorted({f.dni for f in resultados})))
    for i, aviso in avisos.items():
        resultados[i].aviso = AvisoPartes(
            tipo=aviso.tipo,
            texto=aviso.texto,
            idprestamo=aviso.idprestamo,
            importe_cuota=float(aviso.importe_cuota),
            numero_grupo=aviso.numero_grupo,
            cuota_disponible=aviso.cuota_disponible,
            falta=float(aviso.falta),
        )

    por_archivo: dict[str, list[CatalinasControlMultipleFilaResult]] = defaultdict(list)
    for fila in resultados:
        por_archivo[fila.archivo].append(fila)

    return CatalinasControlMultipleResponse(
        haber_estricto=control.haber_estricto,
        tolerancia_pct=control.tolerancia_pct,
        lotes_detectados=control.lotes_detectados,
        periodos_sin_lote=control.periodos_sin_lote,
        resumen=_totalizar(resultados),
        archivos=[_totalizar(filas, archivo) for archivo, filas in por_archivo.items()],
        filas=resultados,
    )


class CatalinasControlMultipleService:
    """Ejecuta el Reporte 08 reutilizando las consultas y el calculo del Reporte 04."""

    def __init__(
        self,
        control_simple: Optional[CatalinasControlSimpleService] = None,
        cargar_cuotas: Callable[[list[str]], list[CuotaMvOracle]] = _cargar_cuotas_mv_por_dnis,
    ):
        self.control_simple = control_simple or CatalinasControlSimpleService()
        self.cargar_cuotas = cargar_cuotas

    def controlar(self, req: CatalinasControlMultipleRequest) -> CatalinasControlMultipleResponse:
        ordenadas = ordenar_filas_control_multiple(req.filas)
        control = self.control_simple.controlar_excel(
            CatalinasControlSimpleRequest(
                filas=[
                    f.model_copy(update={"fila_excel": numero})
                    for numero, f in enumerate(ordenadas, start=1)
                ],
                haber_estricto=req.haber_estricto,
                usar_margen_flexible=True,
                tolerancia_pct=req.tolerancia_pct,
            )
        )
        try:
            return agrupar_control_multiple(ordenadas, control, self.cargar_cuotas)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
