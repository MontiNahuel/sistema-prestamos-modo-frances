import logging
from collections import defaultdict
from datetime import date
from functools import cache
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, computed_field, model_validator
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.core.database import get_db
from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.cuotas_sociales.proyeccion_model import ConfigProyeccionCuotaSocial
from app.features.cuotas_sociales.proyeccion_respuestas import MOTIVOS_PREDETERMINADOS, MOTIVOS_RESPUESTA, padron_con_respuestas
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
    fecha_alta_desde: date | None = None
    fecha_alta_hasta: date | None = None

    @model_validator(mode='after')
    def validar_rango_alta(self):
        if self.fecha_alta_desde and self.fecha_alta_hasta and self.fecha_alta_desde > self.fecha_alta_hasta:
            raise ValueError('La fecha de alta desde no puede ser posterior a la fecha hasta.')
        return self


class Configuracion(BaseModel):
    version: int = Field(ge=0)
    paquetes: list[Paquete]
    admite_fecha_alta_hasta: Literal[True] = True

    @computed_field
    @property
    def paquetes_con_fecha_alta(self) -> list[UUID]:
        return [id_paquete for id_paquete, tipos in _expandir(self.paquetes).items()
                if any(rangos != SIN_CORTE for rangos in tipos.values())]


class Seleccion(BaseModel):
    version: int = Field(ge=0)
    paquete_ids: list[UUID] = Field(min_length=1)
    omitir_fecha_alta_paquete_ids: list[UUID] = Field(default_factory=list)
    excluir_por_ultima_respuesta: bool = False
    motivos_exclusion: set[str] | None = None


RangoAlta = tuple[date | None, date | None]
RangosAlta = frozenset[RangoAlta]
TiposPorFecha = dict[int, RangosAlta]
SIN_CORTE: RangosAlta = frozenset({(None, None)})


def _unir_tipos(*grupos: TiposPorFecha) -> TiposPorFecha:
    """Un tipo entra si cumple al menos uno de los caminos por los que fue incluido."""
    unidos: TiposPorFecha = {}
    for grupo in grupos:
        for tipo, rangos in grupo.items():
            combinados = unidos.get(tipo, frozenset()) | rangos
            unidos[tipo] = SIN_CORTE if (None, None) in combinados else combinados
    return unidos


def _acotar(rangos: RangosAlta, desde: date | None, hasta: date | None) -> RangosAlta:
    interseccion = set()
    for inicio, fin in rangos:
        inferior = max((f for f in (inicio, desde) if f is not None), default=None)
        superior = min((f for f in (fin, hasta) if f is not None), default=None)
        if inferior is None or superior is None or inferior <= superior:
            interseccion.add((inferior, superior))
    return frozenset(interseccion)


def _rangos_publicos(rangos: RangosAlta) -> list[dict[str, date | None]]:
    return [{'desde': desde, 'hasta': hasta} for desde, hasta in sorted(
        rangos, key=lambda intervalo: (intervalo[0] or date.min, intervalo[1] or date.max),
    )]


def _expandir(paquetes: list[Paquete]) -> dict[UUID, TiposPorFecha]:
    por_id = {p.id: p for p in paquetes}
    if len(por_id) != len(paquetes) or len({p.nombre.casefold() for p in paquetes}) != len(paquetes):
        raise HTTPException(422, 'Cada paquete debe tener un nombre distinto.')
    for p in paquetes:
        if not p.tipo_ids and not p.paquete_ids:
            raise HTTPException(422, f'Agregá un tipo de préstamo o un paquete a «{p.nombre}».')
        if any(hijo not in por_id for hijo in p.paquete_ids):
            raise HTTPException(422, f'«{p.nombre}» contiene un paquete que ya no está disponible.')
    orden = TopologicalSorter({p.id: p.paquete_ids for p in paquetes})
    tipos: dict[UUID, TiposPorFecha] = {}
    try:
        for id_paquete in orden.static_order():
            paquete = por_id[id_paquete]
            incluidos = _unir_tipos(dict.fromkeys(paquete.tipo_ids, SIN_CORTE), *(tipos[hijo] for hijo in paquete.paquete_ids))
            desde, hasta = paquete.fecha_alta_desde, paquete.fecha_alta_hasta
            if desde is not None or hasta is not None:
                incluidos = {tipo: _acotar(rangos, desde, hasta) for tipo, rangos in incluidos.items()}
            tipos[id_paquete] = incluidos
    except CycleError as exc:
        raise HTTPException(422, 'Un paquete no puede contenerse a sí mismo, ni a través de otros paquetes.') from exc
    return tipos


def _tipos_coopya(*, contar: bool = False, por_fecha: bool = False) -> list[dict]:
    sql = 'SELECT Id, Nombre, Activo FROM dbo.TipoOrganismos ORDER BY Nombre, Id'
    if contar:
        # Personas.Tipo identifica un solo tipo por persona en las presentaciones de CoopYa.
        fecha_select = ', CAST(p.FechaAlta AS date) AS FechaAlta' if por_fecha else ''
        fecha_grupo = ', CAST(p.FechaAlta AS date)' if por_fecha else ''
        fecha_salida = ', CONVERT(char(10), p.FechaAlta, 23) AS FechaAlta' if por_fecha else ''
        sql = f'''
            SELECT t.Id, t.Nombre, t.Activo, COALESCE(p.Personas, 0) AS Personas,
                   COALESCE(p.NoActivos, 0) AS NoActivos{fecha_salida}
            FROM dbo.TipoOrganismos t
            LEFT JOIN (
                SELECT p.Tipo{fecha_select}, COUNT_BIG(DISTINCT CASE WHEN p.Estado = 1 THEN p.Id END) AS Personas,
                       COUNT_BIG(DISTINCT CASE WHEN p.Estado = 1 THEN NULL ELSE p.Id END) AS NoActivos
                FROM dbo.Personas p
                JOIN dbo.TipoPlanesCs cs ON cs.Id = p.PlanId_CuotaSocial AND cs.Activo = 1
                GROUP BY p.Tipo{fecha_grupo}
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
            if contar and por_fecha:
                columnas.append('fecha_alta')
            filas = [dict(zip(columnas, fila)) for fila in cursor]
            if contar and por_fecha:
                for fila in filas:
                    if fila['fecha_alta'] is not None:
                        fila['fecha_alta'] = date.fromisoformat(fila['fecha_alta'])
            return filas
    except Exception as exc:
        logger.exception('No se pudo consultar el padrón SQL de CoopYa para proyectar cuota social')
        raise HTTPException(503, 'No se pudo consultar CoopYa SQL. Volvé a intentar.') from exc


@router.get('/tipos')
def listar_tipos(perfil: Perfil):
    return _tipos_coopya()


@router.get('/motivos-respuesta')
def listar_motivos_respuesta(perfil: Perfil):
    return [{'id': id_motivo, 'nombre': motivo.nombre, 'excluir_por_defecto': motivo.excluir_por_defecto}
            for id_motivo, motivo in MOTIVOS_RESPUESTA.items()]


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
    omitidos = set(req.omitir_fecha_alta_paquete_ids)
    if not omitidos.issubset(seleccionados):
        raise HTTPException(422, 'Elegí los paquetes antes de cambiar su filtro de alta.')
    por_paquete = {p.id: dict.fromkeys(paquetes[p.id], SIN_CORTE) if p.id in omitidos else paquetes[p.id] for p in elegidos}
    tipos_elegidos = _unir_tipos(*por_paquete.values())
    motivos = set()
    if req.excluir_por_ultima_respuesta:
        motivos = set(MOTIVOS_PREDETERMINADOS) if req.motivos_exclusion is None else req.motivos_exclusion
        if motivos - MOTIVOS_RESPUESTA.keys():
            raise HTTPException(422, 'Algún motivo de exclusión ya no está disponible. Recargá el reporte.')
    por_fecha = any(rangos != SIN_CORTE for tipos in por_paquete.values() for rangos in tipos.values())
    catalogo = {}
    padron = defaultdict(list)
    if motivos:
        catalogo = {t['id']: t for t in _tipos_coopya()}
        try:
            padron.update(padron_con_respuestas(set(tipos_elegidos), motivos))
        except Exception as exc:
            logger.exception('No se pudieron cruzar las respuestas bancarias para la proyección')
            raise HTTPException(503, 'No se pudo cruzar la última respuesta de CoopYa con Oracle. Reintentá o desactivá ese filtro.') from exc
    else:
        for fila in _tipos_coopya(contar=True, por_fecha=por_fecha):
            id_tipo = fila['id']
            catalogo[id_tipo] = {k: fila[k] for k in ('id', 'nombre', 'activo')}
            if id_tipo in tipos_elegidos:
                padron[id_tipo].append((fila.get('fecha_alta'), fila['personas'], fila['no_activos'], 0))
    if not tipos_elegidos.keys() <= catalogo.keys():
        raise HTTPException(422, 'Algunos tipos guardados ya no figuran en CoopYa. Revisá el contenido de los paquetes.')
    valor = DEFAULT_CUOTA_SOCIAL_CENTAVOS

    @cache
    def contar(tipo: int, rangos: RangosAlta) -> tuple[int, int, int]:
        personas = no_activos = descartes = 0
        for fecha, activos, inactivos, descartados in padron[tipo]:
            if rangos == SIN_CORTE or (fecha is not None and any(
                (desde is None or fecha >= desde) and (hasta is None or fecha <= hasta)
                for desde, hasta in rangos
            )):
                personas += activos
                no_activos += inactivos
                descartes += descartados
        return personas, no_activos, descartes

    def resumen(tipos: TiposPorFecha) -> dict[str, int]:
        personas = no_activos = descartes = 0
        for tipo, rangos in tipos.items():
            activos, inactivos, descartados = contar(tipo, rangos)
            personas += activos
            no_activos += inactivos
            descartes += descartados
        return dict(tipos=len(tipos), personas=personas, no_activos=no_activos,
                    descartados_ultima_respuesta=descartes, esperado_centavos=personas * valor)

    return {
        'valor_centavos': valor,
        'filtra_ultima_respuesta': bool(motivos),
        'motivos_aplicados': [motivo.nombre for id_motivo, motivo in MOTIVOS_RESPUESTA.items() if id_motivo in motivos],
        **resumen(tipos_elegidos),
        'paquetes': [{
            'nombre': p.nombre,
            **resumen(por_paquete[p.id]),
            'rangos_alta': _rangos_publicos(frozenset().union(*por_paquete[p.id].values())),
            'tipos_sin_rango_alta': sum(not rangos for rangos in por_paquete[p.id].values()),
            'omite_fecha_alta': p.id in omitidos,
        } for p in elegidos],
        'detalle': [
            {**tipo, 'rangos_alta': _rangos_publicos(tipos_elegidos[id_tipo]), **resumen({id_tipo: tipos_elegidos[id_tipo]})}
            for id_tipo, tipo in catalogo.items() if id_tipo in tipos_elegidos
        ],
    }
