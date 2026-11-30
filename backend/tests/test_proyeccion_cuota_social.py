from datetime import date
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
    assert otro.get(URL + '/paquetes').json() == {'version': 0, 'paquetes': [], 'paquetes_con_fecha_alta': []}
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
    assert http.get(URL + '/paquetes').json() == {'version': 0, 'paquetes': [], 'paquetes_con_fecha_alta': []}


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
    assert [t['fecha_alta_desde'] for t in resultado['detalle']] == ['2026-06-01', '2026-07-01']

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
    assert solapados['detalle'][0]['fecha_alta_desde'] is None
