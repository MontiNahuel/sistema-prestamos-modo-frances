"""Copia temporal del resultado Oracle para paginar y exportar sin repetir la consulta."""
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
import logging
import re
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
import xlsxwriter

from app.integrations.oracle_client import oracle_client

logger = logging.getLogger(__name__)
_directorio = TemporaryDirectory(prefix='prestamos-cobrados-')
_trabajadores = ThreadPoolExecutor(max_workers=2, thread_name_prefix='cobrados')
_lock = Lock()
_consultas = {}
TAMANIO_PAGINA = 50
FILAS_EXCEL = 1_048_575
SQL_PENDIENTES = Path(__file__).with_name('pendientes_mp.sql').read_text(encoding='utf-8')
TIMEOUT_ORACLE_MS = 180_000


class ConsultaReemplazada(Exception):
    """El operador cambió los filtros mientras el resultado estaba en preparación."""


@dataclass
class Consulta:
    id: str
    operador_id: int
    filtros: dict
    generado: str
    acceso: float
    estado: str = 'procesando'
    codigo_error_oracle: str | None = None
    estado_excel: str = 'pendiente'
    lista_excel: str | None = None
    cancelada: Event = field(default_factory=Event)
    trabajo: Future | None = None

    @property
    def modo(self) -> str:
        return self.filtros.get('modo', 'cobrados')

    @property
    def incluye_cuota_social(self) -> bool:
        return self.filtros.get('incluir_cuota_social', True)

    @property
    def contable(self) -> bool:
        return self.filtros.get('liquidacion', False) or self.filtros.get('movimiento_desde') is not None

    @property
    def db(self) -> Path:
        return Path(_directorio.name) / f'{self.id}.sqlite'

    @property
    def excel(self) -> Path:
        return Path(_directorio.name) / f'{self.id}.xlsx'


def _se_puede_eliminar(consulta: Consulta) -> bool:
    return (
        consulta.estado != 'procesando'
        and consulta.estado_excel != 'procesando'
        and (consulta.trabajo is None or consulta.trabajo.done())
    )


def _limpiar() -> None:
    vencimiento = monotonic() - 1800
    for id_consulta, consulta in list(_consultas.items()):
        if consulta.acceso < vencimiento and _se_puede_eliminar(consulta):
            consulta.db.unlink(missing_ok=True)
            consulta.excel.unlink(missing_ok=True)
            del _consultas[id_consulta]


def iniciar(operador_id: int, sql: str, filtros: dict, parametros: dict) -> Consulta:
    with _lock:
        _limpiar()
        previa = next((c for c in _consultas.values() if c.operador_id == operador_id and c.estado == 'procesando'), None)
        if previa and previa.filtros == filtros:
            return previa
        if not previa and sum(c.estado == 'procesando' for c in _consultas.values()) >= 2:
            raise HTTPException(429, 'Hay varias consultas de cobrados en curso. Probá de nuevo en unos minutos.')
        if len(_consultas) >= 8:
            disponibles = [c for c in _consultas.values() if _se_puede_eliminar(c)]
            if not disponibles:
                raise HTTPException(429, 'Hay varios reportes en preparación. Probá de nuevo en unos minutos.')
            anterior = min(disponibles, key=lambda c: c.acceso)
            anterior.db.unlink(missing_ok=True)
            anterior.excel.unlink(missing_ok=True)
            del _consultas[anterior.id]
        consulta = Consulta(uuid4().hex, operador_id, filtros, datetime.now().astimezone().isoformat(), monotonic())
        _consultas[consulta.id] = consulta
        if previa:
            previa.cancelada.set()
            previa.estado = 'reemplazada'
            if previa.trabajo:
                previa.trabajo.cancel()
        consulta.trabajo = _trabajadores.submit(_cargar, consulta, sql, parametros)
        return consulta


def obtener(id_consulta: str, operador_id: int) -> Consulta:
    with _lock:
        _limpiar()
        consulta = _consultas.get(id_consulta)
        if consulta is None or consulta.operador_id != operador_id:
            raise HTTPException(404, 'La consulta ya no está disponible. Volvé a consultar.')
        consulta.acceso = monotonic()
        return consulta


def _convertir(fila, consulta: Consulta):
    (origen, banco, lista, id_lista, importe, id_cobro, id_registro, prestamo, cuota,
     periodo, generacion, tipo, aplicacion, cuenta, producto, plan, importe_aplicado, dni, movimiento,
     id_movimiento, importe_movimiento, estado_lote, reversiones_mes, primera_reversion, ultima_reversion,
     importe_revertido, reversiones_sin_atribuir, idprestador, cuota_social, *adicionales) = fila
    if importe is None:
        raise ValueError('Oracle devolvió un cobro sin importe')
    cobrado = _centavos(importe)
    cuota_social_centavos = _centavos(cuota_social) if cuota_social is not None else None
    if not consulta.incluye_cuota_social and cuota_social_centavos is not None:
        cobrado -= cuota_social_centavos
    if consulta.contable:
        (tipo_cobro, capital, interes, iva, ajuste, recargo,
         prestador, periodo_lote, importe_cuota, tipo_operacion, propietario, apellido, nombre) = adicionales
        comprobante_afip = None
        id_cobro_contable = id_registro_contable = None
        numero_comprobante = tipo_comprobante = None
        codigo_respuesta = estado_presentacion = motivo_respuesta = fecha_respuesta = estado_facturacion = None
    else:
        (comprobante_afip, prestador, codigo_respuesta, estado_presentacion,
         motivo_respuesta, fecha_respuesta, estado_facturacion, id_cobro_contable, id_registro_contable,
         numero_comprobante, tipo_comprobante) = adicionales
        tipo_cobro = capital = interes = iva = ajuste = recargo = None
        periodo_lote = importe_cuota = tipo_operacion = propietario = apellido = nombre = None
    if id_movimiento is not None:
        estado_cruce = 'Asiento vinculado'
    elif estado_lote == 2:
        estado_cruce = 'Respuesta procesada · asiento sin vincular'
    elif estado_lote == 1:
        estado_cruce = 'Respuesta leída, pendiente de imputación'
    else:
        estado_cruce = 'Procesamiento sin confirmar'
    return (
        origen, banco, lista, id_lista, cobrado, id_cobro, id_registro, prestamo, cuota,
        periodo, generacion.isoformat() if generacion else None, tipo, aplicacion.isoformat() if aplicacion else None, cuenta, producto,
        plan, _centavos(importe_aplicado) if importe_aplicado is not None else None,
        dni, movimiento.isoformat() if movimiento else None, id_movimiento,
        _centavos(importe_movimiento) if importe_movimiento is not None else None, estado_lote,
        reversiones_mes, primera_reversion.isoformat() if primera_reversion else None,
        ultima_reversion.isoformat() if ultima_reversion else None,
        _centavos(importe_revertido) if importe_revertido is not None else None, reversiones_sin_atribuir,
        idprestador, cuota_social_centavos, tipo_cobro,
        *(_centavos(x) if x is not None else None for x in (capital, interes, iva, ajuste, recargo)),
        prestador, periodo_lote, _centavos(importe_cuota) if importe_cuota is not None else None,
        tipo_operacion, propietario, apellido, nombre, comprobante_afip,
        codigo_respuesta, estado_presentacion, motivo_respuesta,
        fecha_respuesta.isoformat() if fecha_respuesta else None,
        estado_facturacion, estado_cruce, id_cobro_contable, id_registro_contable,
        numero_comprobante, tipo_comprobante,
    )


def _centavos(importe) -> int:
    return int((Decimal(str(importe)) * 100).quantize(Decimal('1')))


def _verificar_vigencia(consulta: Consulta) -> None:
    if consulta.cancelada.is_set():
        raise ConsultaReemplazada


def _cargar(consulta: Consulta, sql: str, parametros: dict) -> None:
    try:
        _verificar_vigencia(consulta)
        with closing(sqlite3.connect(consulta.db)) as db:
            db.set_progress_handler(consulta.cancelada.is_set, 10_000)
            db.execute('''
                CREATE TABLE detalle (
                    fuente_cobro TEXT, banco TEXT, lista_cobro TEXT, id_lista INTEGER,
                    importe_cobrado_centavos INTEGER NOT NULL, id_cobro INTEGER,
                    id_registro INTEGER, idprestamo INTEGER, idcuota INTEGER,
                    periodohaber TEXT, fechageneracion TEXT, tipo_prestamo TEXT,
                    fecha_aplicacion TEXT, numero_cuenta TEXT, tipo_producto TEXT,
                    plan_producto TEXT, importe_aplicado_centavos INTEGER,
                    dni TEXT, fecha_movimiento TEXT, id_movimiento INTEGER,
                    importe_movimiento_centavos INTEGER, estado_lote INTEGER,
                    reversiones_mes INTEGER, primera_reversion_mes TEXT, ultima_reversion_mes TEXT,
                    importe_revertido_mes_centavos INTEGER, reversiones_sin_atribuir INTEGER,
                    idprestador INTEGER, cuota_social_centavos INTEGER, tipo_cobro TEXT,
                    capital_centavos INTEGER, interes_centavos INTEGER, iva_centavos INTEGER,
                    ajuste_centavos INTEGER, recargo_centavos INTEGER,
                    prestador TEXT, periodo_lote TEXT, importe_cuota_centavos INTEGER,
                    tipo_operacion TEXT, propietario TEXT, apellido TEXT, nombre TEXT, comprobante_afip TEXT,
                    codigo_respuesta TEXT, estado_presentacion TEXT, motivo_respuesta TEXT, fecha_respuesta TEXT,
                    estado_facturacion TEXT, estado_cruce TEXT, id_cobro_contable INTEGER, id_registro_contable INTEGER,
                    numero_comprobante TEXT, tipo_comprobante TEXT
                )
            ''')
            with oracle_client.cursor_consulta(sql, parametros, lote=5000, timeout_ms=TIMEOUT_ORACLE_MS) as cursor:
                while not consulta.cancelada.is_set():
                    lote = cursor.fetchmany(5000)
                    if not lote or consulta.cancelada.is_set():
                        break
                    db.executemany(
                        'INSERT INTO detalle VALUES (' + ', '.join(['?'] * 53) + ')',
                        (_convertir(fila, consulta) for fila in lote),
                    )
            _verificar_vigencia(consulta)
            # Liquidación suma las filas del informe. La conciliación cuenta cada asiento una vez.
            clave_movimiento = 'rowid' if consulta.contable else 'id_movimiento'
            db.executescript(f'''
                CREATE INDEX ix_detalle_lista ON detalle(lista_cobro);
                CREATE INDEX ix_detalle_aplicado ON detalle(lista_cobro) WHERE id_movimiento IS NOT NULL;
                CREATE TABLE cuotas_revertidas AS
                SELECT DISTINCT lista_cobro AS lista, idprestador, idprestamo, idcuota
                FROM detalle
                WHERE importe_revertido_mes_centavos IS NOT NULL
                  AND idprestador IS NOT NULL AND idprestamo IS NOT NULL AND idcuota IS NOT NULL;
                CREATE TABLE listas AS
                WITH movimientos AS (
                    SELECT lista_cobro, COUNT(*) AS movimientos, SUM(importe) AS aplicado,
                           COUNT(revertido) AS movimientos_revertidos, SUM(revertido) AS revertido,
                           COUNT(CASE WHEN sin_atribuir > 0 THEN 1 END) AS movimientos_reversion_sin_atribuir
                    FROM (
                        SELECT lista_cobro, id_movimiento, MAX(importe_movimiento_centavos) AS importe,
                               MAX(importe_revertido_mes_centavos) AS revertido,
                               MAX(reversiones_sin_atribuir) AS sin_atribuir
                        FROM detalle WHERE id_movimiento IS NOT NULL
                        GROUP BY lista_cobro, {clave_movimiento}
                    ) GROUP BY lista_cobro
                )
                SELECT d.lista_cobro AS lista, COUNT(*) AS registros,
                       SUM(d.importe_cobrado_centavos) AS cobrado,
                       SUM(d.importe_cuota_centavos) AS importe_cuota,
                       COALESCE(SUM(d.cuota_social_centavos), 0) AS cuota_social,
                       COUNT(*) - COUNT(d.cuota_social_centavos) AS registros_sin_desglose_cs,
                       COUNT(d.id_movimiento) AS registros_aplicados,
                       COUNT(CASE WHEN d.estado_lote = 2 AND d.id_movimiento IS NULL THEN 1 END)
                           AS registros_procesados_sin_asiento,
                       COUNT(CASE WHEN d.reversiones_mes > 0 THEN 1 END) AS registros_con_reversion,
                       COALESCE(cr.cantidad, 0) AS cuotas_revertidas,
                       COALESCE(m.movimientos, 0) AS movimientos, m.aplicado,
                       COALESCE(m.movimientos_revertidos, 0) AS movimientos_revertidos,
                       COALESCE(m.revertido, 0) AS revertido,
                       m.aplicado - COALESCE(m.revertido, 0) AS aplicado_neto,
                       COALESCE(m.movimientos_reversion_sin_atribuir, 0) AS movimientos_reversion_sin_atribuir,
                       COUNT(CASE WHEN d.id_movimiento IS NOT NULL AND d.importe_aplicado_centavos IS NULL THEN 1 END)
                           AS registros_sin_importe_individual,
                       CASE WHEN COUNT(d.id_movimiento) = COUNT(*) THEN 'Todos los asientos vinculados'
                            WHEN COUNT(d.id_movimiento) > 0 THEN 'Asientos vinculados parcialmente'
                            WHEN COUNT(CASE WHEN d.estado_lote = 2 THEN 1 END) = COUNT(*)
                                THEN 'Respuestas procesadas · asientos sin vincular'
                            WHEN COUNT(CASE WHEN d.estado_lote = 1 THEN 1 END) = COUNT(*)
                                THEN 'Respuesta leída, pendiente de imputación'
                            ELSE 'Asientos sin vincular' END AS estado_imputacion
                FROM detalle d LEFT JOIN movimientos m ON m.lista_cobro = d.lista_cobro
                LEFT JOIN (SELECT lista, COUNT(*) AS cantidad FROM cuotas_revertidas GROUP BY lista) cr
                    ON cr.lista = d.lista_cobro
                GROUP BY d.lista_cobro;
                CREATE UNIQUE INDEX ix_listas ON listas(lista);
                CREATE TABLE facturacion_por_lista AS
                SELECT lista_cobro AS lista, CASE WHEN reversiones_mes > 0 THEN 1 ELSE 0 END AS con_reversion,
                       estado_facturacion,
                       COUNT(*) AS registros, SUM(importe_cobrado_centavos) AS cobrado
                FROM detalle
                WHERE estado_facturacion IS NOT NULL
                GROUP BY lista, con_reversion, estado_facturacion;
                CREATE TABLE detalle_pendiente (
                    lista TEXT NOT NULL, periodohaber TEXT, fechageneracion TEXT NOT NULL,
                    id_registro INTEGER, idprestamo INTEGER, idcuota INTEGER, tipo_prestamo TEXT,
                    dni TEXT, numero_cuenta TEXT, tipo_producto TEXT, plan_producto TEXT,
                    presentado_centavos INTEGER NOT NULL, estado_respuesta TEXT NOT NULL,
                    resultado_presentacion TEXT
                );
            ''')
            banco_id = parametros.get('banco_id')
            if not consulta.contable and banco_id != 0 and (
                banco_id is not None or consulta.modo == 'aplicados'
            ):
                _verificar_vigencia(consulta)
                filtros_pendientes = {k: v for k, v in parametros.items() if k != 'lista'}
                filtros_pendientes['incluir_con_respuesta'] = int(consulta.modo == 'aplicados')
                with oracle_client.cursor_consulta(
                    SQL_PENDIENTES, filtros_pendientes,
                    lote=5000, timeout_ms=TIMEOUT_ORACLE_MS,
                ) as cursor:
                    while not consulta.cancelada.is_set():
                        lote = cursor.fetchmany(5000)
                        if not lote or consulta.cancelada.is_set():
                            break
                        db.executemany(
                            'INSERT INTO detalle_pendiente VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                            ((lista, periodo, fecha.isoformat(), *datos, _centavos(importe), estado, resultado)
                             for lista, periodo, fecha, *datos, importe, estado, resultado in lote),
                        )
            _verificar_vigencia(consulta)
            db.executescript('''
                CREATE INDEX ix_detalle_pendiente_lista ON detalle_pendiente(lista);
                DELETE FROM detalle_pendiente AS p WHERE EXISTS (
                    SELECT 1 FROM detalle d WHERE d.lista_cobro = p.lista AND d.id_registro = p.id_registro
                );
                CREATE TABLE pendientes AS
                SELECT lista, periodohaber, fechageneracion, COUNT(*) AS registros,
                       SUM(presentado_centavos) AS presentado_centavos, MAX(estado_respuesta) AS estado_respuesta
                FROM detalle_pendiente GROUP BY lista, periodohaber, fechageneracion;
                CREATE UNIQUE INDEX ix_pendientes_lista ON pendientes(lista);
            ''')
        estado = 'lista'
    except Exception as exc:
        estado = 'error'
        causa = exc
        while causa is not None:
            codigo = re.search(r'\b(?:ORA-\d{5}|DP[IY]-\d{4})\b', str(causa))
            if codigo:
                consulta.codigo_error_oracle = codigo.group()
                break
            causa = causa.__cause__
        if not consulta.cancelada.is_set():
            logger.exception('Falló la preparación de Revisar cobrados')
    with _lock:
        if consulta.cancelada.is_set():
            estado = 'reemplazada'
        if estado != 'lista':
            consulta.db.unlink(missing_ok=True)
        consulta.estado = estado
        consulta.acceso = monotonic()


def _filtros_detalle(consulta: Consulta, lista: str | None) -> tuple[str, tuple]:
    filtros = []
    if lista:
        filtros.append('lista_cobro = ?')
    if consulta.modo == 'aplicados':
        filtros.append('id_movimiento IS NOT NULL')
    if consulta.filtros.get('solo_reversiones'):
        filtros.append('reversiones_mes > 0')
    return (' WHERE ' + ' AND '.join(filtros) if filtros else '', (lista,) if lista else ())


def _resumen_facturacion(db: sqlite3.Connection, consulta: Consulta, lista: str | None) -> list[dict]:
    return [dict(grupo) for grupo in db.execute(
        '''SELECT estado_facturacion, SUM(registros) AS registros, SUM(cobrado) AS cobrado
           FROM facturacion_por_lista
           WHERE (? IS NULL OR lista = ?) AND (? = 0 OR con_reversion = 1)
           GROUP BY estado_facturacion ORDER BY estado_facturacion''',
        (lista or None, lista or None, int(bool(consulta.filtros.get('solo_reversiones')))),
    )]


def detalle(consulta: Consulta, pagina: int, lista: str | None, incluir_listas: bool, pagina_pendiente: int = 1) -> dict:
    if consulta.estado != 'lista':
        return {'estado': consulta.estado}
    where, params = _filtros_detalle(consulta, lista)
    where_pendientes = ' WHERE lista = ?' if lista else ''
    with closing(sqlite3.connect(consulta.db)) as db:
        db.row_factory = sqlite3.Row
        filas = db.execute(
            f'SELECT * FROM detalle{where} ORDER BY rowid LIMIT ? OFFSET ?',
            (*params, TAMANIO_PAGINA, (pagina - 1) * TAMANIO_PAGINA),
        ).fetchall()
        resumen = db.execute(
            '''SELECT COUNT(*) AS cantidad_listas, COALESCE(SUM(registros), 0) AS registros,
                      COALESCE(SUM(cobrado), 0) AS cobrado, COALESCE(SUM(registros_aplicados), 0) AS registros_aplicados,
                      COALESCE(SUM(cuota_social), 0) AS cuota_social,
                      COALESCE(SUM(registros_sin_desglose_cs), 0) AS registros_sin_desglose_cs,
                      COALESCE(SUM(registros_con_reversion), 0) AS registros_con_reversion,
                      COUNT(aplicado) AS listas_aplicadas, COALESCE(SUM(movimientos), 0) AS movimientos,
                      COALESCE(SUM(movimientos_revertidos), 0) AS movimientos_revertidos,
                      COALESCE(SUM(revertido), 0) AS revertido, SUM(aplicado_neto) AS aplicado_neto,
                      COALESCE(SUM(movimientos_reversion_sin_atribuir), 0) AS movimientos_reversion_sin_atribuir,
                      SUM(aplicado) AS aplicado, SUM(importe_cuota) AS importe_cuota,
                      COALESCE(SUM(registros_sin_importe_individual), 0) AS sin_importe_individual
               FROM listas'''
            + where_pendientes, params,
        ).fetchone()
        cuotas_revertidas = db.execute(
            'SELECT COUNT(*) FROM (SELECT DISTINCT idprestador, idprestamo, idcuota FROM cuotas_revertidas'
            + where_pendientes + ')', params,
        ).fetchone()[0]
        filas_pendientes = db.execute(
            f'SELECT * FROM detalle_pendiente{where_pendientes} ORDER BY rowid LIMIT ? OFFSET ?',
            (*params, TAMANIO_PAGINA, (pagina_pendiente - 1) * TAMANIO_PAGINA),
        )
        columna_detalle = 'registros_aplicados' if consulta.modo == 'aplicados' else 'registros'
        if consulta.filtros.get('solo_reversiones'):
            columna_detalle = 'registros_con_reversion'
        respuesta = {
            'estado': 'lista', 'modo': consulta.modo, 'filas': [dict(f) for f in filas], 'generado': consulta.generado,
            'incluir_cuota_social': consulta.incluye_cuota_social,
            **dict(resumen), 'registros_detalle': resumen[columna_detalle], 'cuotas_revertidas': cuotas_revertidas,
            'filas_pendientes': [dict(f) for f in filas_pendientes],
        }
        if not consulta.contable:
            respuesta['facturacion'] = _resumen_facturacion(db, consulta, lista)
        if incluir_listas:
            respuesta['listas'] = [dict(f) for f in db.execute('SELECT * FROM listas ORDER BY lista')]
            respuesta['pendientes'] = [dict(f) for f in db.execute('SELECT * FROM pendientes ORDER BY fechageneracion, lista')]
        return respuesta


def iniciar_excel(consulta: Consulta, lista: str | None) -> str:
    with _lock:
        if consulta.estado != 'lista':
            raise HTTPException(409, 'Los resultados todavía no están listos.')
        if consulta.estado_excel == 'procesando':
            if consulta.lista_excel != lista:
                raise HTTPException(409, 'Ya se está preparando otro Excel para esta consulta.')
            return consulta.estado_excel
        if consulta.estado_excel == 'lista' and consulta.lista_excel == lista:
            return consulta.estado_excel
        if sum(c.estado_excel == 'procesando' for c in _consultas.values()) >= 2:
            raise HTTPException(429, 'Hay varios Excel en preparación. Intentá nuevamente en unos minutos.')
        consulta.estado_excel = 'procesando'
        consulta.lista_excel = lista
        _trabajadores.submit(_crear_excel, consulta, lista)
        return consulta.estado_excel


def _crear_excel(consulta: Consulta, lista: str | None) -> None:
    where, params = _filtros_detalle(consulta, lista)
    where_pendientes = ' WHERE lista = ?' if lista else ''
    titulo_cobrado = 'Importe cobrado' if consulta.incluye_cuota_social else 'Cobrado menos cuota social verificada'
    columnas = (
        ('dni', 'DNI'),
        ('numero_cuenta', 'Nro. de cuenta'),
        ('fecha_aplicacion', 'Fecha de aplicación'),
        ('fecha_movimiento', 'Fecha de movimiento'),
        ('importe_cobrado_centavos', titulo_cobrado),
        ('idprestamo', 'ID préstamo'),
        ('prestador', 'Prestador'),
        ('tipo_producto', 'Tipo de producto'),
        ('plan_producto', 'Plan del producto'),
        ('importe_aplicado_centavos', 'Importe aplicado'),
        ('id_movimiento', 'ID movimiento contable'),
        ('estado_cruce', 'Cruce con cuenta corriente'),
        ('fechageneracion', 'Fecha de generación'),
        ('tipo_prestamo', 'Tipo de préstamo'),
        ('fuente_cobro', 'Origen'),
        ('banco', 'Banco / canal'),
        ('lista_cobro', 'Lista recuperada'),
        ('id_lista', 'ID lista'),
        ('id_cobro', 'ID cobro'),
        ('id_registro', 'ID registro'),
        ('idcuota', 'Cuota'),
        ('periodohaber', 'Período haber'),
        ('reversiones_mes', 'Impagos candidatos del mes'),
        ('primera_reversion_mes', 'Primera reversión del mes'),
        ('ultima_reversion_mes', 'Última reversión del mes'),
        ('importe_revertido_mes_centavos', 'Revertido verificable del asiento'),
        ('reversiones_sin_atribuir', 'Impagos sin atribuir al asiento'),
        ('cuota_social_centavos', 'Cuota social verificada'),
        ('comprobante_afip', 'Comprobante AFIP'),
        ('numero_comprobante', 'N.º de factura / comprobante'),
        ('tipo_comprobante', 'Tipo de comprobante'),
        ('estado_facturacion', 'Estado de facturación'),
        ('id_cobro_contable', 'ID cobro contable'),
        ('id_registro_contable', 'ID registro contable'),
        ('codigo_respuesta', 'Código de respuesta'),
        ('estado_presentacion', 'Estado de presentación'),
        ('motivo_respuesta', 'Motivo informado'),
        ('fecha_respuesta', 'Recepción de respuesta'),
    )
    if consulta.contable:
        columnas = (
            ('prestador', 'Prestador'), ('banco', 'Canal'), ('idprestamo', 'Préstamo'),
            ('idcuota', 'Cuota'), ('periodohaber', 'Haber de la cuota'),
            ('importe_aplicado_centavos', 'Importe aplicado'), ('fecha_movimiento', 'Fecha de movimiento'),
            ('tipo_operacion', 'Tipo de operación'), ('propietario', 'Propietario'),
            ('importe_cuota_centavos', 'Importe de la cuota'), ('capital_centavos', 'Capital'),
            ('interes_centavos', 'Interés'), ('iva_centavos', 'IVA'), ('recargo_centavos', 'Recargo adm.'),
            ('ajuste_centavos', 'Ajuste'), ('apellido', 'Apellido'), ('nombre', 'Nombre'), ('dni', 'DNI'),
            ('periodo_lote', 'Haber del lote'), ('tipo_cobro', 'Tipo de cobro'),
            ('id_cobro', 'ID lote de cobro'), ('id_movimiento', 'ID asiento'),
        )
    try:
        with closing(sqlite3.connect(consulta.db)) as db, xlsxwriter.Workbook(str(consulta.excel), {
            'constant_memory': True, 'strings_to_formulas': False, 'strings_to_urls': False,
            'tmpdir': _directorio.name, 'use_zip64': True,
        }) as libro:
            db.row_factory = sqlite3.Row
            cabecera = libro.add_format({'bold': True, 'font_color': 'white', 'bg_color': '#1E3A8A'})
            dinero = libro.add_format({'num_format': '"$" #,##0.00'})
            fecha = libro.add_format({'num_format': 'dd/mm/yyyy hh:mm:ss'})
            banco_id = consulta.filtros.get('banco_id')
            banco = 'Todos'
            if banco_id is not None:
                dato_banco = db.execute('SELECT banco FROM detalle LIMIT 1').fetchone()
                banco = dato_banco[0] if dato_banco else (f'Canal {banco_id}' if consulta.contable else ('BNA' if banco_id == 0 else f'Canal MP {banco_id}'))
            condiciones = libro.add_worksheet('Condiciones')
            condiciones.set_column(0, 0, 22)
            condiciones.set_column(1, 1, 45)
            condiciones.write_row(0, 0, ['Filtro', 'Valor'], cabecera)
            condiciones_rows = [
                ('Fuente', 'Oracle histórico'),
                ('Modo', consulta.modo.capitalize()),
                ('Incluir cuota social', 'Sí' if consulta.incluye_cuota_social else 'No'),
                ('Período haber', consulta.filtros.get('periodo_haber') or 'Todos'),
                ('Generación desde', consulta.filtros.get('fecha_desde') or 'Sin límite'),
                ('Generación hasta (inclusive)', consulta.filtros.get('fecha_hasta') or 'Sin límite'),
                *([
                    ('Movimiento desde', consulta.filtros['movimiento_desde']),
                    ('Movimiento hasta', consulta.filtros['movimiento_hasta']),
                ] if consulta.filtros.get('movimiento_desde') else []),
                ('Tipo de préstamo', consulta.filtros.get('tipo_prestamo') or 'Todos'),
                ('Banco / canal', banco),
                ('Prestador', consulta.filtros.get('prestador_id') or 'Todos'),
                ('Lista', lista or 'Todas'),
                ('Detalle', 'Sólo registros con impagos del mismo mes' if consulta.filtros.get('solo_reversiones') else 'Todos los registros del modo consultado'),
                ('Consulta', consulta.generado),
                ('Fechas contables', 'Aplicación: actualización del cobro del mismo día. Movimiento: fecha del asiento en cuenta corriente.'),
                ('Importe cobrado', 'Para MP se usa el importe ajustado de la presentación OK o la respuesta OK vinculada al registro. Al excluir cuota social se resta el componente verificado.'),
                ('Cuota social', 'Cuando el desglose queda sin verificar, se conserva el importe cobrado original. El aplicado mantiene su base contable.'),
                ('Importe aplicado', 'El total suma cada movimiento verificable una sola vez. Si un asiento agrupa registros y no se puede distribuir el monto, el importe individual queda vacío.'),
                ('Reversiones del mes', 'Se usa el mes calendario del movimiento de aplicación. Cada impago atribuible se resta una sola vez por asiento, incluso si figura en varias filas del detalle.'),
                ('Aplicado neto verificable', 'Importe aplicado menos reversiones atribuibles del mismo mes. Los impagos sin atribuir quedan señalados para revisión.'),
                ('Cruce con cuenta corriente', 'La respuesta procesada se informa aunque el reporte no pueda vincular el asiento. Para verificar una reversión se requiere un asiento vinculado.'),
            ]
            if consulta.contable:
                condiciones_rows = [
                    ('Fuente', 'Cuenta corriente de préstamos de Oracle'),
                    ('Haber del lote de cobro', consulta.filtros.get('periodo_haber') or 'Todos'),
                    ('Movimiento desde', consulta.filtros.get('movimiento_desde') or 'Sin límite'),
                    ('Movimiento hasta (inclusive)', consulta.filtros.get('movimiento_hasta') or 'Sin límite'),
                    ('Tipo de préstamo', consulta.filtros.get('tipo_prestamo') or 'Todos'),
                    ('Canal', banco),
                    ('Prestador', consulta.filtros.get('prestador_id') or 'Todos'),
                    ('Tipo de cobro', consulta.filtros.get('tipo_cobro_id') or 'Todos'),
                    ('Cuotas', {1: 'Propias', 2: 'Vendidas'}.get(consulta.filtros.get('estado_cuota'), 'Todas')),
                    ('Lote de cobro', lista or 'Todos'),
                    ('Importe aplicado', 'Importe del movimiento asociado al lote de cobro.'),
                    ('Importe de la cuota', 'Valor de la cuota en Oracle. Se informa por separado del importe aplicado.'),
                    ('Consulta', consulta.generado),
                ]
            for i, fila in enumerate(condiciones_rows, 1):
                condiciones.write_row(i, 0, fila)

            if consulta.contable:
                resumen = libro.add_worksheet('Resumen')
                resumen.set_column(0, 0, 34)
                resumen.set_column(1, 1, 22)
                cantidad, total, importe_cuota = db.execute(
                    '''SELECT COALESCE(SUM(movimientos), 0), COALESCE(SUM(aplicado), 0),
                              SUM(importe_cuota) FROM listas''' + where_pendientes,
                    params,
                ).fetchone()
                resumen.write_row(0, 0, ['Concepto', 'Valor'], cabecera)
                resumen.write_row(1, 0, ['Movimientos aplicados', cantidad])
                resumen.write(2, 0, 'Total aplicado')
                resumen.write_number(2, 1, total / 100, dinero)
                resumen.write(3, 0, 'Total importe de cuotas')
                if importe_cuota is not None:
                    resumen.write_number(3, 1, importe_cuota / 100, dinero)
            else:
                resumen = libro.add_worksheet('Estado por lista')
                resumen.set_column(0, 0, 34)
                resumen.set_column(1, 15, 25)
                resumen.set_column(2, 2, len(titulo_cobrado) + 2)
                resumen.set_column(7, 7, 42)
                resumen.freeze_panes(1, 0)
                resumen.write_row(0, 0, ['Lista', 'Registros cobrados', titulo_cobrado, 'Registros con asiento vinculado',
                                          'Movimientos', 'Aplicado verificable', 'Sin importe individual', 'Cruce con cuenta corriente',
                                          'Movimientos revertidos', 'Revertido verificable del mes', 'Aplicado neto verificable',
                                          'Movimientos con impagos sin atribuir', 'Cuotas con reversión verificada',
                                          'Cuota social verificada', 'Registros sin desglose de cuota social',
                                          'Procesados sin asiento vinculado'], cabecera)
                grupos = db.execute('SELECT * FROM listas' + (' WHERE lista = ?' if lista else '') + ' ORDER BY lista', params)
                for i, grupo in enumerate(grupos, 1):
                    resumen.write_row(i, 0, [grupo['lista'], grupo['registros']])
                    resumen.write_number(i, 2, grupo['cobrado'] / 100, dinero)
                    resumen.write_row(i, 3, [grupo['registros_aplicados'], grupo['movimientos']])
                    if grupo['aplicado'] is not None:
                        resumen.write_number(i, 5, grupo['aplicado'] / 100, dinero)
                    resumen.write_row(i, 6, [grupo['registros_sin_importe_individual'], grupo['estado_imputacion']])
                    resumen.write_number(i, 8, grupo['movimientos_revertidos'])
                    if grupo['aplicado_neto'] is not None:
                        resumen.write_number(i, 9, grupo['revertido'] / 100, dinero)
                        resumen.write_number(i, 10, grupo['aplicado_neto'] / 100, dinero)
                    resumen.write_number(i, 11, grupo['movimientos_reversion_sin_atribuir'])
                    resumen.write_number(i, 12, grupo['cuotas_revertidas'])
                    resumen.write_number(i, 13, grupo['cuota_social'] / 100, dinero)
                    resumen.write_number(i, 14, grupo['registros_sin_desglose_cs'])
                    resumen.write_number(i, 15, grupo['registros_procesados_sin_asiento'])

            hoja = None
            for i, valores in enumerate(db.execute(f'SELECT * FROM detalle{where} ORDER BY rowid', params)):
                parte, fila = divmod(i, FILAS_EXCEL)
                if fila == 0:
                    hoja = libro.add_worksheet('Detalle' if parte == 0 else f'Detalle {parte + 1}')
                    hoja.freeze_panes(1, 0)
                    hoja.set_column(0, len(columnas) - 1, 21)
                    hoja.set_column(1, 1, 26)
                    hoja.set_column(6, 7, 34)
                    hoja.set_column(13, 13, 34)
                    hoja.set_column(4, 4, len(titulo_cobrado) + 2)
                    hoja.set_column(len(columnas) - 6, len(columnas) - 1, 30)
                    hoja.write_row(0, 0, [titulo for _, titulo in columnas], cabecera)
                for columna, (campo, _) in enumerate(columnas):
                    valor = valores[campo]
                    if valor is None:
                        continue
                    if campo.endswith('_centavos'):
                        hoja.write_number(fila + 1, columna, valor / 100, dinero)
                    elif campo in ('fecha_aplicacion', 'fecha_movimiento', 'fechageneracion', 'fecha_respuesta',
                                   'primera_reversion_mes', 'ultima_reversion_mes'):
                        hoja.write_datetime(fila + 1, columna, datetime.fromisoformat(valor), fecha)
                    elif campo in ('dni', 'numero_cuenta'):
                        hoja.write_string(fila + 1, columna, valor)
                    else:
                        hoja.write(fila + 1, columna, valor)
            pendientes = db.execute(
                f'SELECT * FROM pendientes{where_pendientes} ORDER BY fechageneracion, lista', params,
            )
            hoja_pendientes = None
            for i, (nombre, periodo, generacion, cantidad, total, estado_respuesta) in enumerate(pendientes, 1):
                if hoja_pendientes is None:
                    nombre_hoja = 'Presentaciones a revisar' if consulta.modo == 'aplicados' else 'Sin estado de cobro'
                    hoja_pendientes = libro.add_worksheet(nombre_hoja)
                    hoja_pendientes.freeze_panes(1, 0)
                    hoja_pendientes.set_column(0, 0, 44)
                    hoja_pendientes.set_column(1, 4, 24)
                    hoja_pendientes.set_column(5, 5, 42)
                    hoja_pendientes.write_row(0, 0, ['Lista', 'Período haber', 'Generación', 'Registros', 'Importe presentado', 'Estado de la respuesta'], cabecera)
                hoja_pendientes.write_row(i, 0, [nombre, periodo])
                hoja_pendientes.write_datetime(i, 2, datetime.fromisoformat(generacion), fecha)
                hoja_pendientes.write_number(i, 3, cantidad)
                hoja_pendientes.write_number(i, 4, total / 100, dinero)
                hoja_pendientes.write_string(i, 5, estado_respuesta)

            detalle_pendiente = db.execute(f'SELECT * FROM detalle_pendiente{where_pendientes} ORDER BY rowid', params)
            hoja_detalle_pendiente = None
            for i, valores in enumerate(detalle_pendiente):
                parte, fila = divmod(i, FILAS_EXCEL)
                if fila == 0:
                    titulo = 'Detalle a revisar' if consulta.modo == 'aplicados' else 'Detalle sin estado'
                    nombre = titulo if parte == 0 else f'{titulo} {parte + 1}'
                    hoja_detalle_pendiente = libro.add_worksheet(nombre)
                    hoja_detalle_pendiente.freeze_panes(1, 0)
                    hoja_detalle_pendiente.set_column(0, 12, 20)
                    hoja_detalle_pendiente.set_column(1, 1, 26)
                    hoja_detalle_pendiente.set_column(3, 6, 34)
                    hoja_detalle_pendiente.write_row(0, 0, [
                        'DNI', 'Nro. de cuenta', 'ID préstamo', 'Tipo de producto', 'Plan del producto',
                        'Tipo de préstamo', 'Lista', 'ID registro', 'Cuota', 'Período haber',
                        'Fecha de generación', 'Importe presentado', 'Resultado en presentación',
                    ], cabecera)
                hoja_detalle_pendiente.write_row(fila + 1, 0, [
                    valores['dni'], valores['numero_cuenta'], valores['idprestamo'], valores['tipo_producto'],
                    valores['plan_producto'], valores['tipo_prestamo'], valores['lista'], valores['id_registro'],
                    valores['idcuota'], valores['periodohaber'],
                ])
                hoja_detalle_pendiente.write_datetime(fila + 1, 10, datetime.fromisoformat(valores['fechageneracion']), fecha)
                hoja_detalle_pendiente.write_number(fila + 1, 11, valores['presentado_centavos'] / 100, dinero)
                if valores['resultado_presentacion']:
                    hoja_detalle_pendiente.write_string(fila + 1, 12, valores['resultado_presentacion'])
            if not consulta.contable:
                grupos = _resumen_facturacion(db, consulta, lista)
                total = sum(grupo['registros'] for grupo in grupos)
                hoja_facturacion = libro.add_worksheet('Facturación')
                hoja_facturacion.set_column(0, 0, 58)
                hoja_facturacion.set_column(1, 3, 20)
                porcentaje = libro.add_format({'num_format': '0.0%'})
                hoja_facturacion.write_row(0, 0, [
                    'Estado del comprobante AFIP', 'Registros', '% del total', 'Importe cobrado',
                ], cabecera)
                for fila, grupo in enumerate(grupos, start=1):
                    cantidad = grupo['registros']
                    hoja_facturacion.write_row(fila, 0, [grupo['estado_facturacion'], cantidad])
                    if total:
                        hoja_facturacion.write_number(fila, 2, cantidad / total, porcentaje)
                    hoja_facturacion.write_number(fila, 3, grupo.get('cobrado', 0) / 100, dinero)
                hoja_facturacion.write_string(len(grupos) + 2, 0,
                    'La búsqueda en SC_FE_FACTURA_ORIGEN usa ID cobro contable e ID registro contable.')
                hoja_facturacion.write_string(len(grupos) + 3, 0,
                    'Si falta la clave contable, la facturación del registro queda por verificar.')
        estado = 'lista'
    except Exception:
        logger.exception('Falló la exportación de Revisar cobrados')
        consulta.excel.unlink(missing_ok=True)
        estado = 'error'
    with _lock:
        consulta.estado_excel = estado
        consulta.acceso = monotonic()
