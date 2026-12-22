from typing import List, Optional
from fastapi import APIRouter, File, Header, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from app.features.auth.service import AuthService
from app.features.filtros_masivos.personas_fecha_alta import (
    buscar_personas_por_fecha_alta,
    listar_tipos_organismo,
)
from app.features.filtros_masivos.personas_sync_excel import exportar_excel_altas_oracle
from app.features.filtros_masivos.schemas import (
    AgregarRegistrosRequest,
    AgregarRegistrosResponse,
    BancoFiltroMasivo,
    BuscarListasResponse,
    BuscarPorFechaAltaRequest,
    BuscarPorFechaAltaResponse,
    ExportarAltasExcelRequest,
    ListaActualResponse,
    ParsearExcelResponse,
    TipoOrganismoItem,
    UsuarioListaGuardada,
    VersionPersonasResponse,
)
from app.features.filtros_masivos.service import filtros_masivos_service
from app.features.filtros_masivos.xlsx_utils import extraer_id_personas_de_archivo

router = APIRouter(
    prefix="/reportes/monolito/filtros-masivos",
    tags=["Reportes Complementarios del Monolito"],
)

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _extraer_token_obligatorio(authorization: Optional[str]) -> str:
    token = AuthService.limpiar_token(authorization)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Se requiere una sesión activa de CoopYa para operar sobre Filtros Masivos.",
        )
    return token


@router.get("/actual", response_model=ListaActualResponse)
async def obtener_lista_actual(
    banco: BancoFiltroMasivo = Query(...),
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    return await filtros_masivos_service.obtener_lista_actual(token=token, banco=banco)


@router.get("/usuarios", response_model=List[UsuarioListaGuardada])
async def listar_usuarios(
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    return await filtros_masivos_service.listar_usuarios(token=token)


@router.get("/listas", response_model=BuscarListasResponse)
async def buscar_listas(
    usuario_id: Optional[int] = Query(default=None, gt=0),
    banco: Optional[BancoFiltroMasivo] = Query(default=None),
    texto: Optional[str] = Query(default=None, max_length=200),
    pagina: int = Query(default=1, ge=1),
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    return await filtros_masivos_service.buscar_listas(
        token=token,
        usuario_id=usuario_id,
        banco=banco,
        texto=texto,
        pagina=pagina,
    )


@router.get("/listas/{id_version}/personas", response_model=VersionPersonasResponse)
async def obtener_personas_version(
    id_version: int,
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    return await filtros_masivos_service.obtener_personas_version(
        token=token, id_version=id_version
    )


@router.post("/parsear-excel", response_model=ParsearExcelResponse)
async def parsear_excel_id_personas(
    archivo: UploadFile = File(...),
    authorization: Optional[str] = Header(default=None),
):
    _extraer_token_obligatorio(authorization)
    nombre = archivo.filename or "archivo.xlsx"
    if not (nombre.lower().endswith(".xlsx") or nombre.lower().endswith(".csv")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Solo se admiten archivos Excel (.xlsx) o CSV (.csv) con columna IdPersona.",
        )
    contenido = await archivo.read()
    try:
        unicos, duplicados, invalidas = extraer_id_personas_de_archivo(contenido, nombre)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    if not unicos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo no contiene ningún IdPersona numérico válido.",
        )

    return ParsearExcelResponse(
        archivo=nombre,
        total_filas_validas=len(unicos) + duplicados,
        id_personas_unicos=unicos,
        duplicados_en_archivo=duplicados,
        filas_invalidas=invalidas,
    )


@router.post("/agregar", response_model=AgregarRegistrosResponse)
async def agregar_registros_a_lista(
    payload: AgregarRegistrosRequest,
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    return await filtros_masivos_service.agregar_registros(token=token, req=payload)


@router.get("/descargar-actual")
async def descargar_lista_actual(
    banco: BancoFiltroMasivo = Query(...),
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    contenido = await filtros_masivos_service.client.descargar_lista_actual(
        token=token, banco=banco
    )
    return Response(
        content=contenido,
        media_type=_XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="FiltroMasivo_{banco}_Vigente.xlsx"'
        },
    )


@router.get("/descargar-version/{id_version}")
async def descargar_version_guardada(
    id_version: int,
    authorization: Optional[str] = Header(default=None),
):
    token = _extraer_token_obligatorio(authorization)
    contenido = await filtros_masivos_service.client.descargar_lista_guardada(
        token=token, id_version=id_version
    )
    return Response(
        content=contenido,
        media_type=_XLSX_MIME,
        headers={
            "Content-Disposition": f'attachment; filename="FiltroMasivo_Version_{id_version}.xlsx"'
        },
    )


@router.get("/tipos-organismo", response_model=List[TipoOrganismoItem])
def obtener_tipos_organismo(
    authorization: Optional[str] = Header(default=None),
):
    _extraer_token_obligatorio(authorization)
    return listar_tipos_organismo()


@router.post("/buscar-por-fecha-alta", response_model=BuscarPorFechaAltaResponse)
def buscar_por_fecha_alta(
    payload: BuscarPorFechaAltaRequest,
    authorization: Optional[str] = Header(default=None),
):
    _extraer_token_obligatorio(authorization)
    return buscar_personas_por_fecha_alta(
        fecha_desde=payload.fecha_desde,
        fecha_hasta=payload.fecha_hasta,
        tipo_ids=payload.tipo_ids,
        fuente=payload.fuente,
        campo_fecha_oracle=payload.campo_fecha_oracle,
        numero_cuota=payload.numero_cuota,
        solo_cuotas_activas=payload.solo_cuotas_activas,
    )


@router.post("/exportar-excel-altas")
def exportar_excel_altas(
    payload: ExportarAltasExcelRequest,
    authorization: Optional[str] = Header(default=None),
):
    _extraer_token_obligatorio(authorization)
    contenido = exportar_excel_altas_oracle(payload.id_personas)
    return Response(
        content=contenido,
        media_type=_XLSX_MIME,
        headers={
            "Content-Disposition": 'attachment; filename="Altas_Faltantes_CoopYa.xlsx"'
        },
    )
