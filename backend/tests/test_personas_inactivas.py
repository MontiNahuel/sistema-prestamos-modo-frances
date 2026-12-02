from contextlib import closing, contextmanager
from datetime import datetime
from decimal import Decimal
import sqlite3
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.features.personas.controller import router
from app.features.respuestas_bancarias.controller import operador
from app.integrations.coopya_db_client import coopya_db_client


def test_reporte_sin_limite_con_estado_persona_y_orden_sql(monkeypatch):
    class Cursor:
        description = [('Id',), ('EstadoNombre',), ('FechaAlta',), ('CapitalSocial',)]

        def execute(self, sql):
            with closing(sqlite3.connect(':memory:')) as db:
                db.execute("ATTACH DATABASE ':memory:' AS dbo")
                db.execute('CREATE TABLE dbo.Personas (Id INTEGER, Estado INTEGER, FechaAlta TEXT)')
                db.execute('CREATE TABLE dbo.TipoEstados (Id INTEGER, Nombre TEXT)')
                db.executemany('INSERT INTO dbo.TipoEstados VALUES (?, ?)', [(1, 'Activo'), (2, 'Inactivo'), (3, 'Baja')])
                db.executemany('INSERT INTO dbo.Personas VALUES (?, ?, ?)', [
                    (i, {0: 2, 1: 3, 2: None, 3: 99}[i % 4], '2026-11-25') for i in range(1, 126)
                ] + [(126, 1, '2026-11-26'), (127, 2, '2026-11-24')])
                self.rows = db.execute(sql).fetchall()

        def __iter__(self):
            return ((i, estado, datetime.fromisoformat(fecha + 'T10:30:00'), Decimal('12.34'))
                    for i, _, fecha, estado in self.rows)

    @contextmanager
    def connection():
        class Conn:
            def cursor(self):
                return Cursor()
        yield Conn()

    monkeypatch.setattr(coopya_db_client, '_connection', connection)
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    app.dependency_overrides[operador] = lambda: 'operador_verificado'
    response = TestClient(app).get('/api/v1/personas/no-activas')
    assert response.status_code == 200
    rows = response.json()
    assert [row['Id'] for row in rows] == [*range(125, 0, -1), 127]
    assert {row['EstadoNombre'] for row in rows} == {'Inactivo', 'Baja', None}
    assert rows[0]['FechaAlta'] == '2026-11-25T10:30:00'
    assert rows[0]['CapitalSocial'] == 12.34


def test_reporte_exige_autenticacion():
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    assert TestClient(app).get('/api/v1/personas/no-activas').status_code == 401


def test_reporte_error_sql_no_expone_detalles(monkeypatch):
    @contextmanager
    def connection():
        raise RuntimeError('detalle de conexión privado')
        yield

    monkeypatch.setattr(coopya_db_client, '_connection', connection)
    app = FastAPI()
    app.include_router(router, prefix='/api/v1')
    app.dependency_overrides[operador] = lambda: 'operador_verificado'
    response = TestClient(app).get('/api/v1/personas/no-activas')
    assert response.status_code == 503
    assert 'privado' not in response.text
