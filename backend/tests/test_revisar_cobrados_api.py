from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from io import BytesIO
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.parse import urlencode
from zipfile import ZipFile
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.features.revisar_cobrados.controller import router
from app.features.revisar_cobrados import historico
from app.features.auth.controller import get_auth_service, obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.auth.service import AuthService
from app.core.config import settings
from app.integrations.oracle_client import oracle_client


URL = '/api/v1/reportes/revisar-cobrados'


@pytest.fixture(autouse=True)
def consultas_aisladas(monkeypatch, tmp_path):
    monkeypatch.setattr(historico, '_consultas', {})
    monkeypatch.setattr(historico, '_directorio', SimpleNamespace(name=str(tmp_path)))


def client(autenticado=True, operador=7):
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    if autenticado:
        app.dependency_overrides[obtener_perfil_verificado] = lambda: UserProfileResponse(id=operador, usuario='operador_verificado')
    return TestClient(app)


def esperar(http, url):
    fin = monotonic() + 5
    while monotonic() < fin:
        respuesta = http.get(url)
        if respuesta.status_code != 200 or respuesta.json()['estado'] != 'procesando':
            return respuesta
        sleep(0.01)
    pytest.fail('La consulta no terminó a tiempo')


def fila(importe, lista='BNA / BNA - 1', *, movimiento=10, importe_aplicado=Decimal('75.27'),
         importe_movimiento=Decimal('75.27'), estado_lote=2, registro=3, reversiones=(0, None, None, None, 0),
         prestador=66, cuota_social=None, comprobante='no encontrado'):
    return (
        'BNA', 'BNA', lista, 1, importe, 2, registro, 4, 5, '202610', datetime(2026, 11, 3), 'BAPRO',
        datetime(2026, 11, 4, 12, 30) if movimiento else None,
        '0000000100000000000002', 'CONSUMO', 'Plan Gold', importe_aplicado,
        '00112233', datetime(2026, 11, 4, 12, 15) if movimiento else None,
        movimiento, importe_movimiento, estado_lote, *reversiones, prestador, cuota_social,
        *((comprobante, 'Prestador de prueba', '0', 'COBRADO', 'OK', datetime(2026, 11, 4),
           'Cobro contable sin identificar' if comprobante == 'no encontrado' else 'Con comprobante vinculado',
           100 if comprobante != 'no encontrado' else None, 1 if comprobante != 'no encontrado' else None,
           '00007-00012345' if comprobante == '12345' else None, 'Factura B' if comprobante == '12345' else None)
          if comprobante is not None else ()),
    )


def test_aplicados_por_movimiento_no_filtra_generacion_ni_carga_pendientes(monkeypatch):
    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        assert 'fecha_desde' not in params and 'fecha_hasta' not in params
        assert params['movimiento_desde'] == datetime(2026, 11, 4)
        assert params['movimiento_hasta'] == datetime(2026, 11, 4)
        assert 'JOIN prestaprod.prestamocuotas pc' in sql
        assert 'm.fechamovimiento >= :movimiento_desde' in sql
        cobro = fila(Decimal('75.27'), comprobante=None)
        contable = (
            *cobro[:11], None, *cobro[12:], 'COBRO MANUAL',
            Decimal('54.28'), Decimal('16.00'), Decimal('4.99'), None, None,
            'Prestador de prueba', '202610', Decimal('100'), 'NINGUNA', 'NO VENDIDO', 'Prueba', 'Socio',
        )
        lotes = iter([[contable], []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    filtros = {'movimiento_desde': '2026-11-04', 'movimiento_hasta': '2026-11-04'}
    assert http.post(URL, json=filtros).status_code == 422
    r = http.post(URL, json={**filtros, 'modo': 'aplicados'})
    assert r.status_code == 202
    ruta = f"{URL}/consultas/{r.json()['id']}"
    resultado = esperar(http, ruta + '?incluir_listas=true').json()
    assert resultado['registros_aplicados'] == 1
    assert resultado['aplicado'] == 7527
    assert resultado['pendientes'] == []
    assert resultado['filas'][0]['tipo_cobro'] == 'COBRO MANUAL'
    assert resultado['filas'][0]['capital_centavos'] == 5428
    assert resultado['filas'][0]['iva_centavos'] == 499

    excel = ruta + '/excel'
    assert http.post(excel).status_code == 202
    assert esperar(http, excel).json()['estado'] == 'lista'
    descarga = http.get(excel, params={'descargar': True})
    with ZipFile(BytesIO(descarga.content)) as libro:
        assert any(
            b'Movimiento desde' in libro.read(nombre) and b'2026-11-04' in libro.read(nombre)
            for nombre in libro.namelist() if nombre.startswith('xl/worksheets/sheet')
        )


def test_liquidacion_filtra_haber_del_lote_y_totaliza_las_filas_del_excel(monkeypatch):
    cobro = fila(Decimal('75.27'), comprobante=None)
    metadata = ('COBRO ENTE', 50, 20, Decimal('5.27'), None, None)
    base = ('Prestador de prueba', '202508', Decimal('100'))
    propia = (*cobro, *metadata, *base, 'NINGUNA', 'NO VENDIDO', 'Prueba', 'Socio')
    vendida = (*cobro, *metadata, *base, 'VENTA', 'CARTERA', 'Prueba', 'Socio')

    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        assert params['periodo_haber'] == '202508'
        assert params['movimiento_desde'] is params['movimiento_hasta'] is None
        assert params['prestador_id'] == 66
        assert params['tipo_cobro_id'] == 1
        assert params['estado_cuota'] is None
        assert 'c.periodo_haber = :periodo_haber' in sql
        assert 'TRIM(pc.periodohaber) AS haber_cuota' in sql
        assert 'm.idcobro = d.idcobro AND m.idcobroreg = d.idcobroreg' in sql
        lotes = iter([[propia, vendida], []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    filtros = {'modo': 'aplicados', 'liquidacion': True}
    invertido = {**filtros, 'movimiento_desde': '2025-09-16', 'movimiento_hasta': '2025-09-15'}
    assert http.post(URL, json=invertido).status_code == 422
    r = http.post(URL, json={**filtros, 'periodo_haber': '202508', 'prestador_id': 66, 'tipo_cobro_id': 1})
    assert r.status_code == 202
    ruta = f"{URL}/consultas/{r.json()['id']}"
    datos = esperar(http, ruta).json()
    assert datos['movimientos'] == datos['registros_detalle'] == 2
    assert datos['aplicado'] == 15054
    assert datos['importe_cuota'] == 20000
    assert datos['filas'][0]['periodohaber'] == '202610'
    assert datos['filas'][0]['periodo_lote'] == '202508'
    assert datos['filas'][0]['importe_cuota_centavos'] == 10000

    excel = ruta + '/excel'
    assert http.post(excel).status_code == 202
    assert esperar(http, excel).json()['estado'] == 'lista'
    descarga = http.get(excel, params={'descargar': True})
    with ZipFile(BytesIO(descarga.content)) as libro:
        resumen = libro.read('xl/worksheets/sheet2.xml')
        assert b'>150.54<' in resumen and b'>200<' in resumen
        assert b'Neto' not in resumen
        detalle = libro.read('xl/worksheets/sheet3.xml')
        assert b'Haber del lote' in detalle and b'Haber de la cuota' in detalle
        assert b'202508' in detalle and b'202610' in detalle


@pytest.mark.parametrize(
    ('filtros', 'desde', 'hasta'),
    [
        ({'liquidacion': True}, None, None),
        ({'liquidacion': True, 'movimiento_desde': '2025-09-15'}, datetime(2025, 9, 15), None),
        ({'movimiento_hasta': '2025-09-16'}, None, datetime(2025, 9, 16)),
    ],
)
def test_cobranza_aplicada_admite_filtros_vacios_y_fechas_independientes(monkeypatch, filtros, desde, hasta):
    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        assert 'JOIN prestaprod.prestamocuotas pc' in sql
        assert params['movimiento_desde'] == desde
        assert params['movimiento_hasta'] == hasta
        assert all(params[k] is None for k in ('periodo_haber', 'tipo_prestamo', 'banco_id', 'prestador_id', 'tipo_cobro_id', 'estado_cuota'))
        yield SimpleNamespace(fetchmany=lambda size: [])

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    r = http.post(URL, json={'modo': 'aplicados', **filtros})
    assert r.status_code == 202
    ruta = f"{URL}/consultas/{r.json()['id']}"
    datos = esperar(http, ruta).json()
    assert datos['estado'] == 'lista'
    assert datos['modo'] == 'aplicados'


def test_consulta_parametrizada_y_centavos_exactos(monkeypatch):
    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        assert params['fecha_desde'] == datetime(2026, 11, 3)
        assert params['fecha_hasta'] == datetime(2026, 11, 5)
        assert params['tipo_prestamo'] == "Tipo ' especial"
        assert params['prestador_id'] == 66
        assert "Tipo ' especial" not in sql
        assert 'mv_prestamos_mora_completa' in sql.lower()
        confirmado = fila(Decimal('100.27'), comprobante='12345')
        procesado = fila(Decimal('12.51'), 'Otra lista', movimiento=None, importe_aplicado=None,
                         importe_movimiento=None, reversiones=(None, None, None, None, None))
        lotes = iter([[confirmado] * 50 + [procesado], []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))
    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    r = http.post(URL, json={
        'fecha_desde': '2026-11-03', 'fecha_hasta': '2026-11-05',
        'periodo_haber': '202610', 'tipo_prestamo': "Tipo ' especial", 'prestador_id': 66,
    })
    assert r.status_code == 202
    ruta = f"{URL}/consultas/{r.json()['id']}"
    resultado = esperar(http, ruta + '?incluir_listas=true').json()
    assert len(resultado['filas']) == 50
    assert resultado['filas'][0]['importe_cobrado_centavos'] == 10027
    assert resultado['filas'][0]['fecha_aplicacion'] == '2026-11-04T12:30:00'
    assert resultado['filas'][0]['numero_cuenta'] == '0000000100000000000002'
    assert resultado['filas'][0]['dni'] == '00112233'
    assert resultado['filas'][0]['fecha_movimiento'] == '2026-11-04T12:15:00'
    assert resultado['filas'][0]['tipo_producto'] == 'CONSUMO'
    assert resultado['filas'][0]['plan_producto'] == 'Plan Gold'
    assert resultado['filas'][0]['importe_aplicado_centavos'] == 7527
    assert resultado['filas'][0]['comprobante_afip'] == '12345'
    assert resultado['filas'][0]['numero_comprobante'] == '00007-00012345'
    assert resultado['filas'][0]['id_cobro_contable'] == 100
    assert resultado['filas'][0]['id_registro_contable'] == 1
    assert resultado['filas'][0]['prestador'] == 'Prestador de prueba'
    assert resultado['filas'][0]['codigo_respuesta'] == '0'
    assert resultado['filas'][0]['fecha_respuesta'] == '2026-11-04T00:00:00'
    assert resultado['registros'] == 51
    assert resultado['cobrado'] == 502601
    assert len(resultado['listas']) == 2
    segunda_pagina = http.get(ruta, params={'pagina': 2}).json()
    assert len(segunda_pagina['filas']) == 1
    assert resultado['filas'][0]['estado_cruce'] == 'Asiento vinculado'
    assert segunda_pagina['filas'][0]['estado_cruce'] == 'Respuesta procesada · asiento sin vincular'
    assert segunda_pagina['filas'][0]['reversiones_mes'] is None
    otra_lista = next(lista for lista in resultado['listas'] if lista['lista'] == 'Otra lista')
    assert otra_lista['registros_procesados_sin_asiento'] == 1
    assert otra_lista['estado_imputacion'] == 'Respuestas procesadas · asientos sin vincular'
    assert resultado['facturacion'] == segunda_pagina['facturacion'] == [
        {'estado_facturacion': 'Cobro contable sin identificar', 'registros': 1, 'cobrado': 1251},
        {'estado_facturacion': 'Con comprobante vinculado', 'registros': 50, 'cobrado': 501350},
    ]
    assert http.get(ruta, params={'lista': 'Otra lista'}).json()['cobrado'] == 1251
    assert http.get(ruta, params={'lista': 'Otra lista'}).json()['filas'][0]['comprobante_afip'] == 'no encontrado'
    assert http.get(ruta, params={'lista': 'Otra lista'}).json()['facturacion'] == [
        {'estado_facturacion': 'Cobro contable sin identificar', 'registros': 1, 'cobrado': 1251},
    ]
    assert client(operador=8).get(ruta).status_code == 404

    monkeypatch.setattr(historico, 'FILAS_EXCEL', 50)
    excel = ruta + '/excel'
    assert http.post(excel).status_code == 202
    assert esperar(http, excel).json()['estado'] == 'lista'
    archivo = http.get(excel, params={'descargar': True})
    with ZipFile(BytesIO(archivo.content)) as libro:
        assert b'Detalle 2' in libro.read('xl/workbook.xml')
        detalle_excel = libro.read('xl/worksheets/sheet3.xml')
        assert b'0000000100000000000002' in detalle_excel
        assert b'00112233' in detalle_excel
        assert b'r="A2" t="inlineStr"' in detalle_excel
        assert b'r="B2" t="inlineStr"' in detalle_excel
        assert b'Comprobante AFIP' in detalle_excel and b'>12345<' in detalle_excel
        assert b'>00007-00012345<' in detalle_excel and b'>Factura B<' in detalle_excel
        segunda_hoja = libro.read('xl/worksheets/sheet4.xml')
        assert b'>no encontrado<' in segunda_hoja
        assert 'Respuesta procesada · asiento sin vincular'.encode() in segunda_hoja
        assert 'Facturación'.encode() in libro.read('xl/workbook.xml')
        hojas = [libro.read(nombre) for nombre in libro.namelist() if nombre.startswith('xl/worksheets/sheet')]
        facturacion = next(hoja for hoja in hojas if b'Estado del comprobante AFIP' in hoja)
        assert b'>5013.5<' in facturacion and b'>12.51<' in facturacion

    filtro = http.post(URL, json={
        'fecha_desde': '2026-11-03', 'fecha_hasta': '2026-11-05',
        'periodo_haber': '202610', 'tipo_prestamo': "Tipo ' especial", 'solo_reversiones': True, 'prestador_id': 66,
    })
    filtrado = esperar(http, f"{URL}/consultas/{filtro.json()['id']}").json()
    assert filtrado['registros_detalle'] == 0
    assert filtrado['filas'] == []
    assert filtrado['facturacion'] == []
    assert filtrado['registros'] == 51


def test_validaciones_y_autenticacion():
    payload = {'fecha_desde': '2026-11-05', 'fecha_hasta': '2026-11-03'}
    assert client().post('/api/v1/reportes/revisar-cobrados', json=payload).status_code == 422
    payload.update(fecha_hasta='2026-11-05', periodo_haber='202613')
    assert client().post('/api/v1/reportes/revisar-cobrados', json=payload).status_code == 422
    assert client(False).get('/api/v1/reportes/revisar-cobrados/tipos').status_code == 401


def test_retomar_y_reemplazar_consulta_en_curso(monkeypatch):
    inicio = Event()
    soltar = Event()

    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        if params['periodo_haber'] == '202606':
            inicio.set()
            assert soltar.wait(5)
        yield SimpleNamespace(fetchmany=lambda size: [])

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    junio = {'periodo_haber': '202606'}
    anterior = http.post(URL, json=junio)
    assert anterior.status_code == 202
    id_anterior = anterior.json()['id']
    try:
        assert inicio.wait(2)
        assert http.post(URL, json=junio).json()['id'] == id_anterior
        nueva = http.post(URL, json={'periodo_haber': '202607'})
        assert nueva.status_code == 202
        assert nueva.json()['id'] != id_anterior
        assert http.get(f'{URL}/consultas/{id_anterior}').status_code == 409
        assert esperar(http, f"{URL}/consultas/{nueva.json()['id']}").json()['estado'] == 'lista'
    finally:
        soltar.set()
        historico._consultas[id_anterior].trabajo.result(timeout=5)


@pytest.mark.parametrize(('filtros', 'esperados'), [
    ({}, (None, None, None, None)),
    ({'periodo_haber': '202611'}, ('202611', None, None, None)),
    ({'fecha_desde': '2026-11-03'}, (None, datetime(2026, 11, 3), None, None)),
    ({'fecha_hasta': '2026-11-26'}, (None, None, datetime(2026, 11, 26), None)),
    ({'tipo_prestamo': 'BAPRO'}, (None, None, None, 'BAPRO')),
])
def test_filtros_independientes_y_opcionales(monkeypatch, filtros, esperados):
    def iniciar(operador_id, sql, filtros, params):
        assert tuple(params[k] for k in ('periodo_haber', 'fecha_desde', 'fecha_hasta', 'tipo_prestamo')) == esperados
        return SimpleNamespace(id='prueba')

    monkeypatch.setattr(historico, 'iniciar', iniciar)
    endpoint = '/api/v1/reportes/revisar-cobrados'
    assert client().post(endpoint, json=filtros).status_code == 202


def test_catalogo_usa_sesion_coopya_verificada(monkeypatch):
    token = '7cc6fb89-1d5f-4284-bcfb-3e7190c5dc61'
    monkeypatch.setattr(settings, 'COOPYA_DB_ENABLED', True)
    monkeypatch.setattr(oracle_client, 'ejecutar_consulta', lambda *args: (['tipo_prestamo'], [('BAPRO',)]))
    service = AuthService()

    def obtener_perfil(valor):
        assert AuthService.limpiar_token(valor) == token
        return UserProfileResponse(id=7, usuario='operador_verificado')

    monkeypatch.setattr(service, 'obtener_perfil_por_token', obtener_perfil)
    http = client(False)
    http.app.dependency_overrides[get_auth_service] = lambda: service
    endpoint = '/api/v1/reportes/revisar-cobrados/tipos'
    for headers in ({'Authorization': f'bearer {token}'}, {'X-Auth-Token': token}):
        response = http.get(endpoint, headers=headers)
        assert response.status_code == 200
        assert response.json() == ['BAPRO']

    monkeypatch.setattr(
        service, 'obtener_perfil_por_token',
        lambda valor: UserProfileResponse(id=1, usuario='test_operator'),
    )
    assert http.get(endpoint, headers={'Authorization': f'Bearer {token}'}).status_code == 401


def test_error_oracle_no_expone_conexion(monkeypatch):
    def falla(*args):
        raise RuntimeError('detalles privados')
    monkeypatch.setattr(oracle_client, 'ejecutar_consulta', falla)
    r = client().get('/api/v1/reportes/revisar-cobrados/tipos')
    assert r.status_code == 503
    assert 'privados' not in r.text


def test_error_consulta_muestra_codigo_sin_exponer_mensaje_del_servidor(monkeypatch):
    def ejecutar(*args, **kwargs):
        raise RuntimeError('Error Oracle [1013]: ORA-01013 detalles privados')

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    r = http.post(URL, json={'modo': 'aplicados'})
    error = esperar(http, f"{URL}/consultas/{r.json()['id']}")
    assert error.status_code == 503
    assert 'ORA-01013' in error.json()['detail']
    assert 'privados' not in error.text


def test_sin_importe_no_inventa_cero(monkeypatch):
    @contextmanager
    def ejecutar(*args, **kwargs):
        yield SimpleNamespace(fetchmany=lambda size: [fila(None)])
    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    r = http.post(URL, json={})
    assert esperar(http, f"{URL}/consultas/{r.json()['id']}").status_code == 503


def test_presentados_sin_estado_quedan_fuera_del_total_cobrado(monkeypatch):
    lista = 'MP / COMERCIO - DEBITO CBU - 15303'

    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        assert params['banco_id'] == 4
        assert params['periodo_haber'] == '202606'
        filas = [
            (lista, '202606', datetime(2026, 7, 7), 6, 41, 3, 'Comercio', '00112233',
             '0000000100000000000002', 'CONSUMO', 'Plan Gold', Decimal('100.25'), 'Sin respuesta vinculada', None),
            ('Otra lista', '202606', datetime(2026, 7, 8), 1, 42, 4, 'Comercio', '00445566',
             None, 'CONSUMO', None, Decimal('89.95'), 'Respuesta procesada sin registros OK', None),
        ] if sql == historico.SQL_PENDIENTES else []
        lotes = iter([filas, []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    monkeypatch.setattr(historico, 'TAMANIO_PAGINA', 1)
    http = client()
    r = http.post(URL, json={'periodo_haber': '202606', 'banco_id': 4})
    assert r.status_code == 202
    ruta = f"{URL}/consultas/{r.json()['id']}"
    datos = esperar(http, ruta + '?incluir_listas=true').json()
    assert datos['cobrado'] == datos['registros'] == 0
    assert datos['pendientes'][0]['presentado_centavos'] == 10025
    assert datos['pendientes'][0]['estado_respuesta'] == 'Sin respuesta vinculada'
    assert datos['filas_pendientes'][0]['dni'] == '00112233'
    assert datos['filas_pendientes'][0]['numero_cuenta'] == '0000000100000000000002'
    assert http.get(ruta, params={'pagina_pendiente': 2}).json()['filas_pendientes'][0]['presentado_centavos'] == 8995
    assert http.get(ruta, params={'lista': lista, 'pagina_pendiente': 2}).json()['filas_pendientes'] == []
    excel = ruta + '/excel'
    assert http.post(excel, params={'lista': lista}).status_code == 202
    assert esperar(http, f'{excel}?{urlencode({"lista": lista})}').json()['estado'] == 'lista'
    with ZipFile(BytesIO(http.get(excel, params={'lista': lista, 'descargar': True}).content)) as libro:
        assert b'Sin estado de cobro' in libro.read('xl/workbook.xml')
        assert b'Detalle sin estado' in libro.read('xl/workbook.xml')
        detalle_excel = libro.read('xl/worksheets/sheet4.xml')
        assert b'0000000100000000000002' in detalle_excel
        assert b'00112233' in detalle_excel
        assert b'100.25' in detalle_excel
        assert b'89.95' not in detalle_excel
        assert b'Sin respuesta vinculada' in libro.read('xl/worksheets/sheet3.xml')


def test_aplicados_suma_movimiento_agrupado_una_vez_y_reporta_lote_sin_imputar(monkeypatch):
    pendiente = 'BNA / BNA - 2'
    reversiones = (3, datetime(2026, 11, 5), datetime(2026, 11, 6), Decimal('20.17'), 1)
    agrupadas = [
        fila(Decimal('42.50'), importe_aplicado=None, reversiones=reversiones),
        fila(Decimal('38.50'), importe_aplicado=None, registro=4, reversiones=reversiones),
        fila(Decimal('200'), pendiente, movimiento=None, importe_aplicado=None,
             importe_movimiento=None, estado_lote=1),
    ]

    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        lotes = iter([agrupadas if sql != historico.SQL_PENDIENTES else [], []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    id_consulta = http.post(URL, json={'modo': 'aplicados', 'banco_id': 0}).json()['id']
    ruta = f'{URL}/consultas/{id_consulta}'
    datos = esperar(http, ruta + '?incluir_listas=true').json()
    assert datos['modo'] == 'aplicados'
    assert datos['aplicado'] == 7527
    assert datos['revertido'] == 2017
    assert datos['aplicado_neto'] == 5510
    assert datos['movimientos_revertidos'] == datos['movimientos_reversion_sin_atribuir'] == 1
    assert datos['cuotas_revertidas'] == datos['listas'][0]['cuotas_revertidas'] == 1
    assert datos['listas'][0]['aplicado_neto'] == 5510
    assert datos['filas'][1]['ultima_reversion_mes'] == '2026-11-06T00:00:00'
    assert datos['movimientos'] == 1
    assert datos['registros_aplicados'] == datos['sin_importe_individual'] == len(datos['filas']) == 2
    assert datos['listas'][1]['estado_imputacion'] == 'Respuesta leída, pendiente de imputación'
    filtrados = http.get(ruta, params={'lista': pendiente}).json()
    assert filtrados['filas'] == []
    assert filtrados['aplicado'] is None
    assert filtrados['cobrado'] == 20000
    assert filtrados['cuotas_revertidas'] == 0

    excel = ruta + '/excel'
    assert http.post(excel).status_code == 202
    assert esperar(http, excel).json()['estado'] == 'lista'
    descarga = http.get(excel, params={'descargar': True})
    assert 'revisar-aplicados.xlsx' in descarga.headers['content-disposition']
    with ZipFile(BytesIO(descarga.content)) as libro:
        assert b'75.27' in libro.read('xl/worksheets/sheet2.xml')
        assert b'20.17' in libro.read('xl/worksheets/sheet2.xml')
        assert b'55.1' in libro.read('xl/worksheets/sheet2.xml')
        assert b'r="M2"><v>1</v>' in libro.read('xl/worksheets/sheet2.xml')
        assert b'BNA / BNA - 2' not in libro.read('xl/worksheets/sheet3.xml')


def test_cuotas_revertidas_son_unicas_entre_movimientos_y_listas(monkeypatch):
    segunda = 'BNA / BNA - 2'
    fecha = datetime(2026, 11, 5)
    verificada = (1, fecha, fecha, Decimal('20'), 0)
    ambigua = (1, fecha, fecha, None, 1)
    filas = [
        fila(Decimal('100'), movimiento=10, reversiones=verificada),
        fila(Decimal('100'), movimiento=11, reversiones=verificada),
        fila(Decimal('100'), segunda, movimiento=12, reversiones=verificada),
        fila(Decimal('100'), segunda, movimiento=13, reversiones=verificada, prestador=67),
        fila(Decimal('100'), segunda, movimiento=14, reversiones=ambigua, prestador=68),
    ]

    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        lotes = iter([filas, []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    id_consulta = http.post(URL, json={'banco_id': 0}).json()['id']
    ruta = f'{URL}/consultas/{id_consulta}'
    datos = esperar(http, ruta + '?incluir_listas=true').json()
    assert datos['cuotas_revertidas'] == 2
    assert [lista['cuotas_revertidas'] for lista in datos['listas']] == [1, 2]
    assert http.get(ruta, params={'lista': segunda}).json()['cuotas_revertidas'] == 2


def test_excluir_cuota_social_solo_descuenta_el_desglose_verificado(monkeypatch):
    otra = 'BNA / BNA - 2'
    filas = [
        fila(Decimal('100'), cuota_social=Decimal('25.27')),
        fila(Decimal('30'), otra, movimiento=None, importe_aplicado=None, importe_movimiento=None),
        fila(Decimal('10'), otra, movimiento=11, cuota_social=Decimal('0')),
    ]

    @contextmanager
    def ejecutar(sql, params, *, lote, timeout_ms):
        lotes = iter([filas, []])
        yield SimpleNamespace(fetchmany=lambda size: next(lotes))

    monkeypatch.setattr(oracle_client, 'cursor_consulta', ejecutar)
    http = client()
    ids = []
    for incluir, total in [(True, 14000), (False, 11473)]:
        respuesta = http.post(URL, json={'banco_id': 0, 'incluir_cuota_social': incluir})
        ids.append(respuesta.json()['id'])
        ruta = f'{URL}/consultas/{ids[-1]}'
        datos = esperar(http, ruta + '?incluir_listas=true').json()
        assert datos['incluir_cuota_social'] == incluir
        assert datos['cobrado'] == total
        assert datos['cuota_social'] == 2527
        assert datos['registros_sin_desglose_cs'] == 1
        assert datos['aplicado'] == datos['aplicado_neto'] == 15054
        assert datos['filas'][0]['cuota_social_centavos'] == 2527
        assert datos['filas'][1]['importe_cobrado_centavos'] == 3000
        assert sum(lista['cobrado'] for lista in datos['listas']) == total
        assert http.get(ruta, params={'lista': otra}).json()['cobrado'] == 4000
    assert ids[0] != ids[1]

    excel = ruta + '/excel'
    assert http.post(excel).status_code == 202
    assert esperar(http, excel).json()['estado'] == 'lista'
    with ZipFile(BytesIO(http.get(excel, params={'descargar': True}).content)) as libro:
        assert b'Incluir cuota social' in libro.read('xl/worksheets/sheet1.xml')
        assert b'r="C2"' in libro.read('xl/worksheets/sheet2.xml')
        detalle_excel = libro.read('xl/worksheets/sheet3.xml')
        assert b'Cobrado menos cuota social verificada' in detalle_excel
        assert b'>74.73<' in detalle_excel
        assert b'>25.27<' in detalle_excel
