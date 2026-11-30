"""Controlador HTTP para Reportes Extra sobre la base historica Oracle."""

from fastapi import APIRouter, Depends

from app.features.reportes_extra.catalinas_cartera_service import CatalinasCarteraService
from app.features.reportes_extra.catalinas_conciliacion_service import (
    CatalinasConciliacionService,
)
from app.features.reportes_extra.catalinas_control_simple_service import (
    CatalinasControlSimpleRequest,
    CatalinasControlSimpleResponse,
    CatalinasControlSimpleService,
)
from app.features.reportes_extra.catalinas_lotes_service import (
    CatalinasLoteDetalleResponse,
    CatalinasLotesRequest,
    CatalinasLotesResponse,
    CatalinasLotesService,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasCarteraRequest,
    CatalinasCarteraResponse,
    CatalinasConciliacionRequest,
    CatalinasConciliacionResponse,
)
from app.features.reportes_extra.schemas import (
    ReporteExtraCatalinasRequest,
    ReporteExtraCatalinasResponse,
)
from app.features.reportes_extra.service import ReportesExtraService

router = APIRouter(prefix="/reportes-extra", tags=["Reportes Extra"])


def get_reportes_extra_service() -> ReportesExtraService:
    """Instancia el servicio de reportes extra sobre Oracle."""
    return ReportesExtraService()


def get_catalinas_cartera_service() -> CatalinasCarteraService:
    """Instancia el servicio del Reporte 02 (Cartera y Cuotas Catalinas)."""
    return CatalinasCarteraService()


def get_catalinas_conciliacion_service() -> CatalinasConciliacionService:
    """Instancia el servicio del Reporte 03 (Conciliacion y Simulador Excel Catalinas)."""
    return CatalinasConciliacionService()


def get_catalinas_control_simple_service() -> CatalinasControlSimpleService:
    """Instancia el servicio del Reporte 04 (Control Simple Excel Catalinas)."""
    return CatalinasControlSimpleService()


def get_catalinas_lotes_service() -> CatalinasLotesService:
    """Instancia el servicio del Reporte 05 (Auditoria de Lotes Huarpes)."""
    return CatalinasLotesService()


@router.post("/catalinas-cobros", response_model=ReporteExtraCatalinasResponse)
def consultar_cobros_catalinas(
    req: ReporteExtraCatalinasRequest,
    service: ReportesExtraService = Depends(get_reportes_extra_service),
) -> ReporteExtraCatalinasResponse:
    """Ejecuta el reporte de control de cobros Canal 12 / Prestador 68 en Oracle."""
    return service.consultar_cobros_catalinas(req)


@router.post("/catalinas-cartera", response_model=CatalinasCarteraResponse)
def consultar_cartera_catalinas(
    req: CatalinasCarteraRequest,
    service: CatalinasCarteraService = Depends(get_catalinas_cartera_service),
) -> CatalinasCarteraResponse:
    """Ejecuta el reporte de estado de cartera y cuotas (MV + Cobros) en modo solo lectura."""
    return service.consultar_cartera(req)


@router.post("/catalinas-conciliacion", response_model=CatalinasConciliacionResponse)
def simular_conciliacion_catalinas(
    req: CatalinasConciliacionRequest,
    service: CatalinasConciliacionService = Depends(get_catalinas_conciliacion_service),
) -> CatalinasConciliacionResponse:
    """Concilia filas de Excel de rendicion Catalinas contra Oracle y simula imputacion virtual."""
    return service.simular_conciliacion(req)


@router.post("/catalinas-control-simple", response_model=CatalinasControlSimpleResponse)
def controlar_excel_simple_catalinas(
    req: CatalinasControlSimpleRequest,
    service: CatalinasControlSimpleService = Depends(get_catalinas_control_simple_service),
) -> CatalinasControlSimpleResponse:
    """Control binario (Cobrado / No cobrado + error de cobrodetalle) sobre un unico Excel."""
    return service.controlar_excel(req)


@router.post("/catalinas-lotes", response_model=CatalinasLotesResponse)
def listar_lotes_huarpes_catalinas(
    req: CatalinasLotesRequest,
    service: CatalinasLotesService = Depends(get_catalinas_lotes_service),
) -> CatalinasLotesResponse:
    """Audita los lotes (IDCOBRO) de Huarpes Canal 12 con actividad Catalinas y alertas."""
    return service.listar_lotes(req)


@router.get("/catalinas-lotes/{idcobro}/detalle", response_model=CatalinasLoteDetalleResponse)
def obtener_detalle_lote_huarpes(
    idcobro: int,
    service: CatalinasLotesService = Depends(get_catalinas_lotes_service),
) -> CatalinasLoteDetalleResponse:
    """Obtiene el detalle interno de registros Catalinas (Prestador 68) dentro de un IDCOBRO."""
    return service.obtener_detalle_lote(idcobro)
