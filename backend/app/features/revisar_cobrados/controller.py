"""Reporte web sobre cobros confirmados de la base histórica Oracle."""
from datetime import date, datetime
import logging
from pathlib import Path
from typing import Literal, Optional
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.revisar_cobrados import historico
from app.integrations.oracle_client import oracle_client

router = APIRouter(
    prefix='/reportes/revisar-cobrados',
    tags=['Reportes'],
    dependencies=[Depends(obtener_perfil_verificado)],
)
logger = logging.getLogger(__name__)
SQL = Path(__file__).with_name('consulta.sql').read_text(encoding='utf-8')
SQL_APLICADOS = Path(__file__).with_name('aplicados.sql').read_text(encoding='utf-8')


class FiltrosCobrados(BaseModel):
    modo: Literal['cobrados', 'aplicados'] = 'cobrados'
    liquidacion: bool = False
    prestador_id: Optional[int] = Field(default=None, gt=0)
    tipo_cobro_id: Optional[int] = Field(default=None, gt=0)
    estado_cuota: Literal[1, 2] | None = None
    solo_reversiones: bool = False
    incluir_cuota_social: bool = True
    periodo_haber: Optional[str] = Field(default=None, max_length=6)
    fecha_desde: Optional[date] = None
    fecha_hasta: Optional[date] = None
    movimiento_desde: Optional[date] = None
    movimiento_hasta: Optional[date] = None
    tipo_prestamo: Optional[str] = Field(default=None, max_length=200)
    banco_id: Optional[int] = Field(default=None, ge=0)

    @field_validator('periodo_haber')
    @classmethod
    def periodo_valido(cls, valor):
        """Acepta todos los períodos o un mes AAAAMM válido."""
        if valor is None or not valor.strip():
            return None
        if len(valor) != 6 or not valor.isascii() or not valor.isdigit():
            raise ValueError('El período debe tener formato AAAAMM.')
        if not 1 <= int(valor[-2:]) <= 12 or int(valor[:4]) < 1900:
            raise ValueError('El período haber no es válido.')
        return valor

    @model_validator(mode='after')
    def rango_valido(self):
        """Rechaza rangos invertidos de generación."""
        if self.fecha_desde and self.fecha_hasta and self.fecha_desde > self.fecha_hasta:
            raise ValueError('La fecha desde no puede ser posterior a la fecha hasta.')
        if self.movimiento_desde or self.movimiento_hasta:
            if self.modo != 'aplicados' or not self.movimiento_desde or not self.movimiento_hasta:
                raise ValueError('Ingresá ambas fechas de movimiento para consultar aplicados.')
            if self.movimiento_desde > self.movimiento_hasta:
                raise ValueError('La fecha de movimiento desde no puede ser posterior a hasta.')
        if self.liquidacion:
            if self.modo != 'aplicados':
                raise ValueError('La liquidación corresponde a Cobranzas aplicadas.')
            if not self.periodo_haber and not self.movimiento_desde:
                raise ValueError('Ingresá el haber del lote o un rango de fechas de movimiento.')
        return self


def ejecutar(sql, params=None):
    """Consulta Oracle con binds, sin incluir detalles de conexión en errores HTTP."""
    try:
        return oracle_client.ejecutar_consulta(sql, params)
    except Exception as exc:
        logger.exception('No se pudo ejecutar el reporte Revisar cobrados en Oracle')
        if not oracle_client.enabled:
            detalle = 'Oracle está deshabilitado en el backend (ORACLE_ENABLED=false).'
        elif not getattr(oracle_client, '_thick_initialized', False):
            detalle = 'El backend no inicializó Oracle Instant Client. Revisá el log de inicio del servicio.'
        elif 'no está instalado' in str(exc).lower():
            detalle = 'Falta instalar python-oracledb en el backend.'
        else:
            detalle = 'No se pudo conectar o consultar Oracle. Revisá conectividad, credenciales y el log del backend.'
        raise HTTPException(503, detalle) from None


@router.get('/tipos')
def tipos(contable: bool = False):
    """Carga el catálogo correspondiente al origen del reporte."""
    sql = (
        'SELECT DISTINCT descripcion FROM prestaprod.tipoprestamo WHERE descripcion IS NOT NULL ORDER BY descripcion'
        if contable else
        'SELECT DISTINCT tipo_prestamo FROM prestaprod.MV_PRESTAMOS_MORA_COMPLETA WHERE tipo_prestamo IS NOT NULL ORDER BY tipo_prestamo'
    )
    _, filas = ejecutar(sql)
    return [fila[0] for fila in filas]


@router.get('/bancos')
def bancos(contable: bool = False):
    """Distingue el canal del cobro contable del canal de presentación MP."""
    if contable:
        _, filas = ejecutar('SELECT idcanal, descripcion FROM prestaprod.canal WHERE descripcion IS NOT NULL ORDER BY descripcion')
        return [{'id': id_canal, 'nombre': nombre} for id_canal, nombre in filas]
    _, filas = ejecutar('SELECT idcanalcobro, descripcion FROM prestaprod.mp_canalcobro WHERE descripcion IS NOT NULL ORDER BY descripcion')
    return [{'id': 0, 'nombre': 'BNA'}] + [{'id': id_canal, 'nombre': nombre} for id_canal, nombre in filas]


@router.get('/prestadores')
def prestadores():
    _, filas = ejecutar('SELECT idprestador, descripcion FROM prestaprod.prestador ORDER BY descripcion')
    return [{'id': codigo, 'nombre': nombre} for codigo, nombre in filas]


@router.get('/tipos-cobro')
def tipos_cobro():
    _, filas = ejecutar(
        "SELECT idtipocobro, descripcion FROM prestaprod.tipocobro "
        "WHERE idtipocobro IN (1, 3, 5) AND habilitado = 'H' ORDER BY descripcion"
    )
    return [{'id': codigo, 'nombre': nombre} for codigo, nombre in filas]


@router.post('', status_code=202)
def consultar(req: FiltrosCobrados, perfil: UserProfileResponse = Depends(obtener_perfil_verificado)):
    """Prepara el resultado completo sin bloquear la petición web."""
    parametros = {
        'periodo_haber': req.periodo_haber,
        'tipo_prestamo': req.tipo_prestamo or None,
        'banco_id': req.banco_id,
    }
    filtros = req.model_dump(mode='json')
    if req.liquidacion or req.movimiento_desde:
        parametros.update(
            movimiento_desde=datetime.combine(req.movimiento_desde, datetime.min.time()) if req.movimiento_desde else None,
            movimiento_hasta=datetime.combine(req.movimiento_hasta, datetime.min.time()) if req.movimiento_hasta else None,
            prestador_id=req.prestador_id, tipo_cobro_id=req.tipo_cobro_id, estado_cuota=req.estado_cuota,
        )
        filtros.update(incluir_cuota_social=True, solo_reversiones=False)
        sql = SQL_APLICADOS
    else:
        parametros.update(
            fecha_desde=datetime.combine(req.fecha_desde, datetime.min.time()) if req.fecha_desde else None,
            fecha_hasta=datetime.combine(req.fecha_hasta, datetime.min.time()) if req.fecha_hasta else None,
            lista=None,
        )
        sql = SQL
    consulta = historico.iniciar(perfil.id, sql, filtros, parametros)
    return {'id': consulta.id}


@router.get('/consultas/{id_consulta}')
def detalle(
    id_consulta: str, pagina: int = 1, lista: Optional[str] = None, incluir_listas: bool = False,
    pagina_pendiente: int = 1,
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
):
    if not 1 <= pagina <= 1_000_000 or not 1 <= pagina_pendiente <= 1_000_000:
        raise HTTPException(422, 'Página inválida.')
    consulta = historico.obtener(id_consulta, perfil.id)
    if consulta.estado == 'reemplazada':
        raise HTTPException(409, 'Esta consulta fue reemplazada por otra más reciente.')
    if consulta.estado == 'error':
        if consulta.codigo_error_oracle in ('ORA-01013', 'DPI-1067', 'DPY-4024'):
            raise HTTPException(503, f'Oracle superó el tiempo de espera ({consulta.codigo_error_oracle}). Probá con un período más corto.')
        referencia = f' Código Oracle: {consulta.codigo_error_oracle}.' if consulta.codigo_error_oracle else ''
        raise HTTPException(503, f'No se pudo preparar el reporte con Oracle.{referencia}')
    return historico.detalle(consulta, pagina, lista, incluir_listas, pagina_pendiente)


@router.post('/consultas/{id_consulta}/excel', status_code=202)
def preparar_excel(
    id_consulta: str, lista: Optional[str] = None,
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
):
    consulta = historico.obtener(id_consulta, perfil.id)
    return {'estado': historico.iniciar_excel(consulta, lista)}


@router.get('/consultas/{id_consulta}/excel')
def excel(
    id_consulta: str, lista: Optional[str] = None, descargar: bool = False,
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
):
    consulta = historico.obtener(id_consulta, perfil.id)
    if consulta.lista_excel != lista or consulta.estado_excel in ('pendiente', 'error'):
        raise HTTPException(409, 'El Excel no está disponible. Volvé a prepararlo.')
    if not descargar or consulta.estado_excel != 'lista':
        return {'estado': consulta.estado_excel}
    return FileResponse(
        consulta.excel, filename=f'revisar-{consulta.modo}.xlsx',
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Cache-Control': 'private, no-store'},
    )
