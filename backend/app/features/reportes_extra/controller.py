"""Controlador HTTP para Reportes Extra sobre la base historica Oracle."""

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.reportes_extra.amsesa_personas_schemas import (
    AmsesaBuscarPersonasRequest,
    AmsesaBuscarPersonasResponse,
    ModoBusquedaAmsesa,
    ParsearExcelAmsesaResponse,
)
from app.features.reportes_extra.amsesa_personas_service import (
    AmsesaPersonasService,
    parsear_archivo_amsesa,
)

from app.features.reportes_extra.catalinas_cartera_service import CatalinasCarteraService
from app.features.reportes_extra.catalinas_conciliacion_service import (
    CatalinasConciliacionService,
)
from app.features.reportes_extra.catalinas_control_multiple_service import (
    CatalinasControlMultipleRequest,
    CatalinasControlMultipleResponse,
    CatalinasControlMultipleService,
)
from app.features.reportes_extra.catalinas_control_simple_service import (
    CatalinasControlSimpleRequest,
    CatalinasControlSimpleResponse,
    CatalinasControlSimpleService,
)
from app.features.reportes_extra import catalinas_rendiciones as rendiciones
from app.features.reportes_extra.catalinas_cuenta_corriente_service import (
    CuentaCorrienteResponse,
    CuentaCorrienteService,
)
from app.features.reportes_extra.catalinas_imputaciones_historial import (
    RegistrarImputacionesRequest,
    RegistrarImputacionesResponse,
    anular,
    cargar_vigentes,
    registrar,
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
from app.features.reportes_extra.impagos_service import FiltrosImpagos, ImpagoFila, listar_impagos
from app.features.reportes_extra.schemas import (
    ReporteExtraCatalinasRequest,
    ReporteExtraCatalinasResponse,
)
from app.features.reportes_extra.service import ReportesExtraService

router = APIRouter(prefix="/reportes-extra", tags=["Reportes Extra"])


@router.post("/impagos", response_model=list[ImpagoFila], dependencies=[Depends(obtener_perfil_verificado)])
def consultar_impagos(filtros: FiltrosImpagos) -> list[ImpagoFila]:
    """Consulta los impagos e impagos manuales registrados en Oracle."""
    return listar_impagos(filtros)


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


def get_catalinas_control_multiple_service(
    db: Session = Depends(get_db),
) -> CatalinasControlMultipleService:
    """Instancia el servicio del Reporte 08 (Control Multiple Excel Catalinas)."""
    return CatalinasControlMultipleService(lambda dnis: cargar_vigentes(db, dnis))


def get_catalinas_lotes_service() -> CatalinasLotesService:
    """Instancia el servicio del Reporte 05 (Auditoria de Lotes Huarpes)."""
    return CatalinasLotesService()


def get_amsesa_personas_service() -> AmsesaPersonasService:
    """Instancia el servicio del Reporte 06 (Busqueda Amsesa en prestaprod.persona)."""
    return AmsesaPersonasService()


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


@router.post(
    "/catalinas-control-multiple",
    response_model=CatalinasControlMultipleResponse,
    dependencies=[Depends(obtener_perfil_verificado)],
)
def controlar_excel_multiple_catalinas(
    req: CatalinasControlMultipleRequest,
    service: CatalinasControlMultipleService = Depends(get_catalinas_control_multiple_service),
) -> CatalinasControlMultipleResponse:
    """Control de varios Excel en una sola corrida: cobrado, imputable o para revisar."""
    return service.controlar(req)


@router.post(
    "/catalinas-control-multiple/imputaciones", response_model=RegistrarImputacionesResponse
)
def registrar_imputaciones_catalinas(
    req: RegistrarImputacionesRequest,
    db: Session = Depends(get_db),
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
) -> RegistrarImputacionesResponse:
    """Guarda en el historial lo que sale en el CSV, o lo que una persona confirma o descarta."""
    return registrar(db, req, perfil.usuario)


@router.post("/catalinas-control-multiple/imputaciones/{operacion}/anular")
def anular_imputaciones_catalinas(
    operacion: str,
    db: Session = Depends(get_db),
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
) -> dict[str, int]:
    """Deja sin efecto una operacion del historial, por ejemplo un CSV que no se cargo."""
    return {"anuladas": anular(db, operacion, perfil.usuario)}


@router.get(
    "/catalinas-cuenta-corriente/rendiciones",
    response_model=list[rendiciones.RendicionResumen],
    dependencies=[Depends(obtener_perfil_verificado)],
)
def listar_rendiciones_catalinas(db: Session = Depends(get_db)) -> list[rendiciones.RendicionResumen]:
    """Excel de Huarpes guardados y vigentes."""
    return rendiciones.listar(db)


@router.post(
    "/catalinas-cuenta-corriente/rendiciones", response_model=list[rendiciones.ResultadoGuardado]
)
def guardar_rendiciones_catalinas(
    req: rendiciones.GuardarRendicionesRequest,
    db: Session = Depends(get_db),
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
) -> list[rendiciones.ResultadoGuardado]:
    """Guarda Excel completos. Si el mes ya tiene uno, pide definir si lo reemplaza o se suma."""
    return rendiciones.guardar(db, req, perfil.usuario)


@router.post("/catalinas-cuenta-corriente/rendiciones/{rendicion_id}/quitar")
def quitar_rendicion_catalinas(
    rendicion_id: int,
    db: Session = Depends(get_db),
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
) -> dict[str, int]:
    """Saca un Excel de las cuentas. Queda guardado quien lo quito y cuando."""
    rendiciones.quitar(db, rendicion_id, perfil.usuario)
    return {"quitada": rendicion_id}


@router.get(
    "/catalinas-cuenta-corriente",
    response_model=CuentaCorrienteResponse,
    dependencies=[Depends(obtener_perfil_verificado)],
)
def calcular_cuenta_corriente_catalinas(
    db: Session = Depends(get_db),
) -> CuentaCorrienteResponse:
    """Arma la cuenta de cada persona con los Excel guardados y Oracle. No imputa ni guarda nada."""
    return CuentaCorrienteService(
        lambda: rendiciones.filas_vigentes(db), lambda dnis: cargar_vigentes(db, dnis)
    ).calcular()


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


@router.post("/amsesa-personas/parsear-excel", response_model=ParsearExcelAmsesaResponse)
async def parsear_excel_amsesa(
    archivo: UploadFile = File(...),
    modo: ModoBusquedaAmsesa = Query(default="documento_nro"),
) -> ParsearExcelAmsesaResponse:
    """Lee un Excel/CSV validando la columna exacta documento_nro o idsocio."""
    nombre = archivo.filename or "archivo.xlsx"
    if not (nombre.lower().endswith(".xlsx") or nombre.lower().endswith(".csv")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Solo se admiten archivos Excel (.xlsx) o CSV (.csv).",
        )
    contenido = await archivo.read()
    return parsear_archivo_amsesa(contenido=contenido, nombre_archivo=nombre, modo=modo)


@router.post("/amsesa-personas/buscar", response_model=AmsesaBuscarPersonasResponse)
def buscar_personas_amsesa(
    req: AmsesaBuscarPersonasRequest,
    service: AmsesaPersonasService = Depends(get_amsesa_personas_service),
) -> AmsesaBuscarPersonasResponse:
    """Busca personas Amsesa en prestaprod.persona (y cooprod.socio para idsocio)."""
    return service.buscar(req)
