"""Reporte de cuotas de CoopYa, sólo lectura."""

from fastapi import APIRouter, Depends, Response

from app.features.auth.controller import obtener_perfil_verificado
from app.features.cuotas_coopya.service import ConsultaCuotas, FiltrosCuotas, PaginaCuotas, crear_excel, paginar

router = APIRouter(prefix="/reportes/monolito/cuotas", tags=["Reportes Monolito"],
                   dependencies=[Depends(obtener_perfil_verificado)])


@router.post("", response_model=PaginaCuotas)
def consultar(consulta: ConsultaCuotas) -> PaginaCuotas:
    """Muestra las cuotas de CoopYa por haber con el resultado de su cobro."""
    return paginar(consulta)


@router.post("/excel")
def descargar(filtros: FiltrosCuotas) -> Response:
    """Descarga en Excel todas las cuotas filtradas."""
    return Response(crear_excel(filtros), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
