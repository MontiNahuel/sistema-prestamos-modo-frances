import logging
from graphlib import CycleError, TopologicalSorter
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.database import get_db
from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.cuotas_sociales.proyeccion_model import ConfigProyeccionCuotaSocial
from app.features.cuotas_sociales.schemas import DEFAULT_CUOTA_SOCIAL_CENTAVOS
from app.integrations.coopya_db_client import coopya_db_client

router = APIRouter(prefix='/reportes/proyeccion-cuota-social', tags=['Reportes'])
logger = logging.getLogger(__name__)
Perfil = Annotated[UserProfileResponse, Depends(obtener_perfil_verificado)]
Db = Annotated[Session, Depends(get_db)]


class Paquete(BaseModel):
    id: UUID
    nombre: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    tipo_ids: list[Annotated[int, Field(gt=0)]] = Field(default_factory=list)
    paquete_ids: list[UUID] = Field(default_factory=list)


class Configuracion(BaseModel):
    version: int = Field(ge=0)
    paquetes: list[Paquete]


class Seleccion(BaseModel):
    version: int = Field(ge=0)
    paquete_ids: list[UUID] = Field(min_length=1)


def _expandir(paquetes: list[Paquete]) -> dict[UUID, set[int]]:
    por_id = {p.id: p for p in paquetes}
    if len(por_id) != len(paquetes) or len({p.nombre.casefold() for p in paquetes}) != len(paquetes):
        raise HTTPException(422, 'Cada paquete debe tener un nombre distinto.')
    for p in paquetes:
        if not p.tipo_ids and not p.paquete_ids:
            raise HTTPException(422, f'Agregá un tipo de préstamo o un paquete a «{p.nombre}».')
        if any(hijo not in por_id for hijo in p.paquete_ids):
            raise HTTPException(422, f'«{p.nombre}» contiene un paquete que ya no está disponible.')
    orden = TopologicalSorter({p.id: p.paquete_ids for p in paquetes})
    tipos: dict[UUID, set[int]] = {}
    try:
        for id_paquete in orden.static_order():
            paquete = por_id[id_paquete]
            tipos[id_paquete] = set(paquete.tipo_ids).union(*(tipos[hijo] for hijo in paquete.paquete_ids))
    except CycleError as exc:
        raise HTTPException(422, 'Un paquete no puede contenerse a sí mismo, ni a través de otros paquetes.') from exc
    return tipos


def _tipos_coopya(*, contar: bool = False) -> list[dict]:
    sql = 'SELECT Id, Nombre, Activo FROM dbo.TipoOrganismos ORDER BY Nombre, Id'
    if contar:
        # Personas.Tipo identifica un solo tipo por persona en las presentaciones de CoopYa.
        sql = '''
            SELECT t.Id, t.Nombre, t.Activo, COALESCE(p.Personas, 0) AS Personas,
                   COALESCE(p.NoActivos, 0) AS NoActivos
            FROM dbo.TipoOrganismos t
            LEFT JOIN (
                SELECT p.Tipo, COUNT_BIG(DISTINCT CASE WHEN p.Estado = 1 THEN p.Id END) AS Personas,
                       COUNT_BIG(DISTINCT CASE WHEN p.Estado = 1 THEN NULL ELSE p.Id END) AS NoActivos
                FROM dbo.Personas p
                JOIN dbo.TipoPlanesCs cs ON cs.Id = p.PlanId_CuotaSocial AND cs.Activo = 1
                GROUP BY p.Tipo
            ) p ON p.Tipo = t.Id
            ORDER BY t.Nombre, t.Id
        '''
    try:
        with coopya_db_client._connection() as conn:
            if conn is None:
                raise RuntimeError('La conexión a CoopYa está deshabilitada')
            cursor = conn.cursor()
            cursor.execute(sql)
            columnas = ['id', 'nombre', 'activo'] + (['personas', 'no_activos'] if contar else [])
            return [dict(zip(columnas, fila)) for fila in cursor]
    except Exception as exc:
        logger.exception('No se pudo consultar el padrón SQL de CoopYa para proyectar cuota social')
        raise HTTPException(503, 'No se pudo consultar CoopYa SQL. Volvé a intentar.') from exc


@router.get('/tipos')
def listar_tipos(perfil: Perfil):
    return _tipos_coopya()


@router.get('/paquetes', response_model=Configuracion)
def listar_paquetes(perfil: Perfil, db: Db):
    config = db.get(ConfigProyeccionCuotaSocial, perfil.id)
    return Configuracion(version=config.version, paquetes=config.paquetes) if config else Configuracion(version=0, paquetes=[])


@router.put('/paquetes', response_model=Configuracion)
def guardar_paquetes(req: Configuracion, perfil: Perfil, db: Db):
    config = db.get(ConfigProyeccionCuotaSocial, perfil.id)
    if req.version != (config.version if config else 0):
        raise HTTPException(409, 'Tus paquetes cambiaron en otra pestaña. Recargalos antes de guardar.')
    tipos_configurados = set().union(*_expandir(req.paquetes).values())
    if tipos_configurados and not tipos_configurados.issubset({t['id'] for t in _tipos_coopya()}):
        raise HTTPException(422, 'Algunos tipos ya no figuran en CoopYa. Quitalos antes de guardar.')
    paquete_json = [p.model_dump(mode='json') for p in req.paquetes]
    if config is None:
        config = ConfigProyeccionCuotaSocial(operador_id=perfil.id)
        db.add(config)
    config.usuario = perfil.usuario
    config.paquetes = paquete_json
    try:
        db.flush()
        resultado = Configuracion(version=config.version, paquetes=req.paquetes)
        db.commit()
    except (IntegrityError, StaleDataError) as exc:
        db.rollback()
        raise HTTPException(409, 'Tus paquetes cambiaron en otra pestaña. Recargalos antes de guardar.') from exc
    return resultado


@router.post('/calcular')
def calcular(req: Seleccion, perfil: Perfil, db: Db):
    configuracion = listar_paquetes(perfil, db)
    if req.version != configuracion.version:
        raise HTTPException(409, 'Tus paquetes cambiaron en otra pestaña. Recargalos antes de calcular.')
    seleccionados = set(req.paquete_ids)
    elegidos = [p for p in configuracion.paquetes if p.id in seleccionados]
    if len(elegidos) != len(seleccionados):
        raise HTTPException(404, 'Alguno de los paquetes seleccionados ya no está disponible.')
    paquetes = _expandir(configuracion.paquetes)
    tipos_elegidos = set().union(*(paquetes[p.id] for p in elegidos))
    catalogo = {t['id']: t for t in _tipos_coopya(contar=True)}
    if not tipos_elegidos.issubset(catalogo):
        raise HTTPException(422, 'Algunos tipos guardados ya no figuran en CoopYa. Revisá el contenido de los paquetes.')
    valor = DEFAULT_CUOTA_SOCIAL_CENTAVOS

    def resumen(tipos: set[int]) -> dict[str, int]:
        personas = sum(catalogo[tipo]['personas'] for tipo in tipos)
        no_activos = sum(catalogo[tipo]['no_activos'] for tipo in tipos)
        return dict(tipos=len(tipos), personas=personas, no_activos=no_activos, esperado_centavos=personas * valor)

    return {
        'valor_centavos': valor,
        **resumen(tipos_elegidos),
        'paquetes': [{'nombre': p.nombre, **resumen(paquetes[p.id])} for p in elegidos],
        'detalle': [
            {**tipo, 'esperado_centavos': tipo['personas'] * valor}
            for tipo in catalogo.values() if tipo['id'] in tipos_elegidos
        ],
    }
