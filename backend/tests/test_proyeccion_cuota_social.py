from datetime import date, datetime
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import get_db
from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.cuotas_sociales import proyeccion
from app.features.cuotas_sociales.proyeccion_model import ConfigProyeccionCuotaSocial
from app.features.cuotas_sociales.proyeccion_respuestas import MOTIVOS_PREDETERMINADOS, _cruzar_respuestas, _descarta

URL = '/api/v1/reportes/proyeccion-cuota-social'


@pytest.fixture
def app(monkeypatch):
    engine = create_engine('sqlite://', connect_args={'check_same_thread': False}, poolclass=StaticPool)
    ConfigProyeccionCuotaSocial.__table__.create(engine)
    api = FastAPI()
    api.include_router(proyeccion.router, prefix='/api/v1')

    def db():
        with Session(engine) as sesion:
            yield sesion

    def tipos(*, contar=False, por_fecha=False):
        catalogo = [{'id': 2, 'nombre': 'ANSES', 'activo': True}, {'id': 3, 'nombre': 'BAPRO', 'activo': True}]
        if por_fecha:
            return [
                {**catalogo[0], 'fecha_alta': None, 'personas': 1, 'no_activos': 1},
                {**catalogo[0], 'fecha_alta': date(2026, 1, 1), 'personas': 2, 'no_activos': 0},
                {**catalogo[0], 'fecha_alta': date(2026, 6, 1), 'personas': 4, 'no_activos': 1},
                {**catalogo[0], 'fecha_alta': date(2026, 7, 1), 'personas': 3, 'no_activos': 1},
                {**catalogo[1], 'fecha_alta': date(2026, 4, 1), 'personas': 1, 'no_activos': 1},
                {**catalogo[1], 'fecha_alta': date(2026, 6, 1), 'personas': 2, 'no_activos': 0},
                {**catalogo[1], 'fecha_alta': date(2026, 7, 1), 'personas': 1, 'no_activos': 1},
            ]
        if contar:
            for t, (personas, no_activos) in zip(catalogo, ((10, 3), (4, 2))):
                t.update(personas=personas, no_activos=no_activos)
        return catalogo

    monkeypatch.setattr(proyeccion, '_tipos_coopya', tipos)
    api.dependency_overrides[get_db] = db
    api.state.engine = engine
    yield api
    engine.dispose()


def iniciar(app, id_operador):
    app.dependency_overrides[obtener_perfil_verificado] = lambda: UserProfileResponse(id=id_operador, usuario=f'operador{id_operador}')
    return TestClient(app)


def paquete(nombre, tipos=(), hijos=(), **opciones):
    return {'id': str(uuid4()), 'nombre': nombre, 'tipo_ids': list(tipos), 'paquete_ids': list(hijos), **opciones}


def test_paquetes_privados_con_anidacion_y_total_sin_duplicar(app):
    http = iniciar(app, 7)
    base = paquete('Jubilación', [2])
    combinado = paquete('Bancos', [2, 3], [base['id']])
    general = paquete('General', hijos=[combinado['id']])
    payload = {'version': 0, 'paquetes': [general, combinado, base]}
    guardado = http.put(URL + '/paquetes', json=payload)
    assert guardado.status_code == 200, guardado.text
    assert http.get(URL + '/paquetes').json() == guardado.json()
    with Session(app.state.engine) as db:
        assert db.get(ConfigProyeccionCuotaSocial, 7).usuario == 'operador7'

    version = guardado.json()['version']
    seleccion = {'version': version, 'paquete_ids': [base['id'], general['id']]}
    resultado = http.post(URL + '/calcular', json=seleccion).json()
    assert resultado['personas'] == 14
    assert resultado['no_activos'] == 5
    assert resultado['esperado_centavos'] == 7_700_000
    assert [p['personas'] for p in resultado['paquetes']] == [14, 10]
    assert [p['no_activos'] for p in resultado['paquetes']] == [5, 3]
    assert [t['personas'] for t in resultado['detalle']] == [10, 4]
    assert [t['no_activos'] for t in resultado['detalle']] == [3, 2]

    base['nombre'] = 'ANSES'
    assert http.put(URL + '/paquetes', json={**payload, 'version': version}).json()['version'] > version
    assert http.post(URL + '/calcular', json=seleccion).status_code == 409
    assert http.put(URL + '/paquetes', json=payload).status_code == 409

    otro = iniciar(app, 8)
    assert otro.get(URL + '/paquetes').json() == {'version': 0, 'paquetes': [], 'paquetes_con_fecha_alta': [], 'admite_fecha_alta_hasta': True}
    assert otro.post(URL + '/calcular', json={**seleccion, 'version': 0}).status_code == 404


def test_rechaza_ciclos_referencias_inexistentes_y_tipos_fuera_de_catalogo(app):
    assert TestClient(app).get(URL + '/paquetes').status_code == 401
    http = iniciar(app, 7)
    uno = paquete('Uno', [2])
    dos = paquete('Dos', hijos=[uno['id']])
    uno['paquete_ids'] = [dos['id']]
    assert http.put(URL + '/paquetes', json={'version': 0, 'paquetes': [uno, dos]}).status_code == 422
    assert http.put(URL + '/paquetes', json={'version': 0, 'paquetes': [dos]}).status_code == 422
    assert http.put(URL + '/paquetes', json={'version': 0, 'paquetes': [paquete('Otro', [99])]}).status_code == 422
    assert http.get(URL + '/paquetes').json() == {'version': 0, 'paquetes': [], 'paquetes_con_fecha_alta': [], 'admite_fecha_alta_hasta': True}


def test_fecha_de_alta_inclusiva_por_paquete_y_omision_sin_cambiar_guardado(app):
    http = iniciar(app, 7)
    base = paquete('Jubilación', [2], fecha_alta_desde='2026-06-01')
    general = paquete('General', [3], [base['id']], fecha_alta_desde='2026-07-01')
    heredado = paquete('Jubilación agrupada', hijos=[base['id']])
    sin_fecha = paquete('Histórico', [2])
    guardado = http.put(URL + '/paquetes', json={'version': 0, 'paquetes': [base, general, heredado, sin_fecha]})
    assert guardado.status_code == 200, guardado.text
    config = guardado.json()
    assert set(config['paquetes_con_fecha_alta']) == {base['id'], general['id'], heredado['id']}

    seleccion = {'version': config['version'], 'paquete_ids': [base['id'], general['id']]}
    resultado = http.post(URL + '/calcular', json=seleccion).json()
    assert (resultado['personas'], resultado['no_activos'], resultado['esperado_centavos']) == (8, 3, 4_400_000)
    assert [p['personas'] for p in resultado['paquetes']] == [7, 4]
    assert [t['rangos_alta'] for t in resultado['detalle']] == [
        [{'desde': '2026-06-01', 'hasta': None}, {'desde': '2026-07-01', 'hasta': None}],
        [{'desde': '2026-07-01', 'hasta': None}],
    ]

    consulta_sin_fecha = {**seleccion, 'omitir_fecha_alta_paquete_ids': [base['id']]}
    sin_corte_base = http.post(URL + '/calcular', json=consulta_sin_fecha).json()
    assert sin_corte_base['personas'] == 11
    assert sin_corte_base['paquetes'][0]['omite_fecha_alta']
    assert sin_corte_base['paquetes'][1]['personas'] == 4
    assert http.get(URL + '/paquetes').json() == config

    consulta_sin_fecha.update(paquete_ids=[general['id']], omitir_fecha_alta_paquete_ids=[general['id']])
    assert http.post(URL + '/calcular', json=consulta_sin_fecha).json()['personas'] == 14
    consulta_sin_fecha['omitir_fecha_alta_paquete_ids'] = [base['id']]
    assert http.post(URL + '/calcular', json=consulta_sin_fecha).status_code == 422

    solapados = http.post(URL + '/calcular', json={**seleccion, 'paquete_ids': [base['id'], sin_fecha['id']]}).json()
    assert solapados['personas'] == 10
    assert solapados['detalle'][0]['rangos_alta'] == [{'desde': None, 'hasta': None}]


def test_fecha_tope_y_union_de_rangos_separados(app):
    http = iniciar(app, 7)
    enero = paquete('Hasta enero', [2], fecha_alta_hasta='2026-01-01')
    julio = paquete('Julio', [2], fecha_alta_desde='2026-07-01', fecha_alta_hasta='2026-07-01')
    ambos = paquete('Enero y julio', hijos=[enero['id'], julio['id']])
    acotado = paquete('Con tope de junio', hijos=[ambos['id']], fecha_alta_hasta='2026-06-01')
    disjunto = paquete('Solo junio', hijos=[ambos['id']], fecha_alta_desde='2026-06-01', fecha_alta_hasta='2026-06-01')
    guardado = http.put(URL + '/paquetes', json={'version': 0, 'paquetes': [enero, julio, ambos, acotado, disjunto]})
    assert guardado.status_code == 200, guardado.text
    config = guardado.json()
    assert config['admite_fecha_alta_hasta']
    assert config['paquetes'][0]['fecha_alta_desde'] is None
    assert config['paquetes'][0]['fecha_alta_hasta'] == '2026-01-01'

    def calcular(paquetes, omitir=()):
        response = http.post(URL + '/calcular', json={
            'version': config['version'], 'paquete_ids': [p['id'] for p in paquetes],
            'omitir_fecha_alta_paquete_ids': [p['id'] for p in omitir],
        })
        assert response.status_code == 200, response.text
        return response.json()

    normal = calcular([enero, julio, ambos])
    assert (normal['personas'], normal['no_activos'], normal['esperado_centavos']) == (5, 1, 2_750_000)
    assert normal['detalle'][0]['rangos_alta'] == [
        {'desde': None, 'hasta': '2026-01-01'}, {'desde': '2026-07-01', 'hasta': '2026-07-01'},
    ]
    assert calcular([acotado])['personas'] == 2
    vacio = calcular([disjunto])
    assert vacio['personas'] == 0
    assert vacio['paquetes'][0]['tipos_sin_rango_alta'] == 1
    assert calcular([disjunto], [disjunto])['personas'] == 10
    assert http.get(URL + '/paquetes').json() == config

    enero['fecha_alta_desde'] = '2026-02-01'
    r = http.put(URL + '/paquetes', json={'version': config['version'], 'paquetes': [enero]})
    assert r.status_code == 422


def test_cruce_por_identidad_y_ultima_respuesta_definitiva():
    personas = {
        id_persona: (2, 1, f'0012.345.67{id_persona}', '2026-06-01')
        for id_persona in range(1, 7)
    }
    envio = datetime(2026, 11, 20)
    oracle = [
        (1, 12345671, 'D.N.I.', envio, 'ERROR', 'CUENTA BLOQUEADA'),
        (2, 12345672, 'D.N.I.', envio, 'PENDIENTE', 'REVERSADO'),
        (3, 99999999, 'D.N.I.', envio, 'ERROR', 'CUENTA CERRADA'),
        (4, 12345674, 'D.N.I.', envio, 'ERROR', 'CUENTA CERRADA'),
        (4, 12345674, 'D.N.I.', envio, 'COBRADO', None),
        (5, 12345675, 'D.N.I.', envio, 'FALTA DE FONDOS', 'FALTA DE FONDOS'),
    ]
    coopya = [
        (2, '2026-11-23', 'BANCO', 'OK', 'COBRADO', None, None),
        (5, '2026-11-19', 'BANCO', 'R02', 'RECHAZADO', None, None),
        (6, '2026-11-25', 'REVERSION', None, 'PENDIENTE', None, None),
    ]
    assert _cruzar_respuestas(personas, oracle, coopya, set(MOTIVOS_PREDETERMINADOS)) == {2: [date(2026, 6, 1)] * 2}
    assert _cruzar_respuestas(personas, oracle, coopya, {'cuenta_bloqueada'}) == {2: [date(2026, 6, 1)]}
    assert _cruzar_respuestas(personas, oracle, coopya, {'cuenta_cerrada'}) == {}
    assert _descarta({'cuenta_cerrada'}, 'R02', 'Cuenta cerrada o suspendida')
    assert _descarta({'falta_fondos'}, 'MONTO SUP. AL DISPONIBLE')
    assert _descarta({'falta_fondos'}, 'R10')
    assert not _descarta(MOTIVOS_PREDETERMINADOS, 'Rechazo de reversión del originante', 'R10', 'Falta de fondos')


def test_filtro_bancario_opcional_respeta_alta_y_no_duplica_descartes(app, monkeypatch):
    def padron(tipos, motivos):
        assert tipos == {2, 3}
        if motivos == {'cuenta_bloqueada'}:
            return {2: [(date(2026, 6, 1), 6, 1, 1)], 3: [(date(2026, 6, 1), 4, 2, 0)]}
        assert motivos == MOTIVOS_PREDETERMINADOS
        return {2: [(date(2026, 5, 31), 4, 3, 1), (date(2026, 6, 1), 5, 0, 2)],
                3: [(date(2026, 6, 1), 3, 2, 1)]}

    monkeypatch.setattr(proyeccion, 'padron_con_respuestas', padron)
    http = iniciar(app, 7)
    a = paquete('A', [2], fecha_alta_desde='2026-06-01')
    b = paquete('B', [3], [a['id']])
    guardado = http.put(URL + '/paquetes', json={'version': 0, 'paquetes': [a, b]}).json()
    seleccion = {'version': guardado['version'], 'paquete_ids': [a['id'], b['id']]}
    normal = http.post(URL + '/calcular', json=seleccion).json()
    con_filtro = http.post(URL + '/calcular', json={**seleccion, 'excluir_por_ultima_respuesta': True}).json()
    assert not normal['filtra_ultima_respuesta'] and normal['descartados_ultima_respuesta'] == 0
    assert con_filtro['filtra_ultima_respuesta']
    assert con_filtro['descartados_ultima_respuesta'] == 3
    assert con_filtro['personas'] == 8 and con_filtro['esperado_centavos'] == 4_400_000
    assert con_filtro['no_activos'] == 2
    assert [p['descartados_ultima_respuesta'] for p in con_filtro['paquetes']] == [2, 3]
    solicitud = {**seleccion, 'excluir_por_ultima_respuesta': True}
    solo_bloqueadas = http.post(URL + '/calcular', json={**solicitud, 'motivos_exclusion': ['cuenta_bloqueada']}).json()
    assert solo_bloqueadas['motivos_aplicados'] == ['Cuenta bloqueada']
    assert solo_bloqueadas['descartados_ultima_respuesta'] == 1
    sin_motivos = http.post(URL + '/calcular', json={**solicitud, 'motivos_exclusion': []}).json()
    assert sin_motivos == normal
    assert http.post(URL + '/calcular', json={**solicitud, 'motivos_exclusion': ['inexistente']}).status_code == 422
    catalogo = http.get(URL + '/motivos-respuesta').json()
    assert {m['id'] for m in catalogo if m['excluir_por_defecto']} == MOTIVOS_PREDETERMINADOS
