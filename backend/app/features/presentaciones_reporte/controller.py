"""API del reporte de presentaciones de CoopYa SQL."""

from datetime import date, datetime
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel
import pyodbc

from app.features.auth.controller import obtener_perfil_verificado
from app.features.presentaciones_reporte.prestadores import Origen, prestadores_por_lista
from app.features.presentaciones_reporte.repository import (
    Canal,
    listar_empresas_presentadas,
    listar_presentaciones,
    obtener_detalle,
)

router = APIRouter(
    prefix="/reportes/presentaciones",
    tags=["Reportes"],
    dependencies=[Depends(obtener_perfil_verificado)],
)
logger = logging.getLogger(__name__)

NumeroSql = Annotated[int | None, Query(ge=0, le=2147483647)]


class Prestador(BaseModel):
    id: int
    nombre: str


class Presentacion(BaseModel):
    canal: Canal
    nro_archivo: int
    nombre_archivo: str | None
    fecha_generacion: datetime | None
    fecha_impacto: date | None
    fecha_impacto_hasta: date | None
    tipo_exportacion: str | None
    empresa_cuit: str | None
    empresa_nombre: str | None
    tipo_importe: str | None
    registros: int | None
    importe_centavos: int | None
    prestadores: list[Prestador]
    prestadores_origen: Origen | None


class PaginaPresentaciones(BaseModel):
    filas: list[Presentacion]
    hay_siguiente: bool
    prestadores_disponibles: list[Prestador]
    prestadores_disponibles_error: bool


class EmpresaPresentada(BaseModel):
    cuit: str
    nombre: str | None


class GrupoOrganismo(BaseModel):
    nombre: str | None
    registros: int
    personas: int
    importe_centavos: int | None


class TipoOrganismoDetalle(GrupoOrganismo):
    tipo_id: int | None


class OrganismoDetalle(GrupoOrganismo):
    organismo_id: int | None


class DetallePresentacion(BaseModel):
    operador: str | None
    personas: int
    tipos_organismo: list[TipoOrganismoDetalle]
    organismos: list[OrganismoDetalle]


def error_sql() -> HTTPException:
    """Registra el fallo sin exponer información de conexión al usuario."""
    logger.exception("No se pudo consultar el reporte de presentaciones en CoopYa SQL")
    return HTTPException(503, "No se pudo consultar el reporte en CoopYa SQL.")


@router.get("", response_model=PaginaPresentaciones)
def listar(
    canal: Canal | None = None,
    nro_archivo: NumeroSql = None,
    archivo: Annotated[str | None, Query(max_length=200)] = None,
    desde: date | None = None,
    hasta: date | None = None,
    tipo_organismo_id: NumeroSql = None,
    offset: Annotated[int, Query(ge=0, le=2147483647)] = 0,
    limite: Annotated[int, Query(ge=1, le=100)] = 50,
    empresa_cuit: Annotated[str | None, Query(pattern=r"^[0-9]{11}$")] = None,
    prestador_id: Annotated[int | None, Query(gt=0)] = None,
):
    """Lista presentaciones generadas en SQL según los filtros aplicados."""
    if desde and hasta and desde > hasta:
        raise HTTPException(422, "La fecha desde debe ser anterior o igual a la fecha hasta.")
    error_prestadores = False
    try:
        por_lista = prestadores_por_lista()
    except (pyodbc.Error, RuntimeError):
        logger.exception("No se pudieron verificar los prestadores de las presentaciones")
        if prestador_id is not None:
            raise HTTPException(503, "No se pudo consultar el filtro por prestador.") from None
        por_lista = {}
        error_prestadores = True

    listas_prestador = None
    if prestador_id is not None:
        listas_prestador = [
            lista for lista, dato in por_lista.items() if prestador_id in dato.prestadores
        ]
    try:
        filas, hay_siguiente = listar_presentaciones(
            canal, nro_archivo, archivo, desde, hasta, tipo_organismo_id, offset, limite,
            empresa_cuit=empresa_cuit,
            listas_prestador=listas_prestador,
        )
    except (pyodbc.Error, RuntimeError):
        raise error_sql() from None
    catalogo = {}
    for dato in por_lista.values():
        catalogo.update(dato.prestadores)
    for fila in filas:
        dato = por_lista.get((fila["canal"], fila["nro_archivo"]))
        origen = dato.origen if dato else None
        if origen is None and fila["tipo_importe"] == "CuotaSocial":
            origen = "solo_cuota_social"
        fila["prestadores_origen"] = origen
        fila["prestadores"] = [
            {"id": codigo, "nombre": nombre}
            for codigo, nombre in sorted(dato.prestadores.items() if dato else ())
        ]
    return PaginaPresentaciones(
        filas=filas,
        hay_siguiente=hay_siguiente,
        prestadores_disponibles=[
            Prestador(id=codigo, nombre=nombre)
            for codigo, nombre in sorted(catalogo.items(), key=lambda par: (par[1], par[0]))
        ],
        prestadores_disponibles_error=error_prestadores,
    )


@router.get("/empresas", response_model=list[EmpresaPresentada])
def empresas():
    """Devuelve las empresas identificadas en las listas del reporte."""
    try:
        return listar_empresas_presentadas()
    except (pyodbc.Error, RuntimeError):
        raise error_sql() from None


@router.get("/{canal}/{nro_archivo}", response_model=DetallePresentacion)
def detalle(canal: Canal, nro_archivo: Annotated[int, Path(ge=0, le=2147483647)]):
    """Consulta el desglose de una presentación del listado."""
    try:
        resultado = obtener_detalle(canal, nro_archivo)
    except (pyodbc.Error, RuntimeError):
        raise error_sql() from None
    if resultado is None:
        raise HTTPException(404, "No se encontró la presentación.")
    return resultado
