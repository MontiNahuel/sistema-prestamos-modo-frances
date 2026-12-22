from datetime import date
import io
import zipfile
import pytest
import xlsxwriter
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.features.filtros_masivos import controller as fm_controller
from app.features.filtros_masivos import personas_fecha_alta as fm_fecha_alta
from app.features.filtros_masivos.schemas import (
    AgregarRegistrosRequest,
    BuscarPorFechaAltaRequest,
)
from app.features.filtros_masivos.service import FiltrosMasivosService
from app.features.filtros_masivos.xlsx_utils import (
    extraer_id_personas_de_archivo,
    generar_xlsx_id_personas,
)


def _crear_xlsx_custom(encabezado: str, valores: list) -> bytes:
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    ws = wb.add_worksheet()
    ws.write(0, 0, encabezado)
    for idx, val in enumerate(valores, start=1):
        if isinstance(val, int):
            ws.write_number(idx, 0, val)
        else:
            ws.write_string(idx, 0, str(val))
    wb.close()
    return buf.getvalue()


class FakeMonolitoClient:
    def __init__(self):
        self.lista_actual = {
            "success": True,
            "data": [
                {"idPersona": 100, "apellido": "PEREZ", "nombre": "ANA", "numeroDoc": "20111222", "estado": "ACTIVA"},
                {"idPersona": 200, "apellido": "GOMEZ", "nombre": "LUIS", "numeroDoc": "25333444", "estado": "ACTIVA"},
            ],
            "resumen": {
                "idVersion": 50,
                "descripcion": "Lista base vigente",
                "origen": "EXCEL",
                "total": 2,
                "activas": 2,
                "inactivas": 0,
                "inexistentes": 0,
            },
        }
        self.version_xlsx = generar_xlsx_id_personas([10, 20, 30])
        self.ultima_importacion = None
        self.respuesta_importacion = {
            "ok": True,
            "idVersion": 99,
            "cantidadInsertada": 4,
            "activos": 4,
            "inactivos": 0,
            "mensaje": "Importado OK",
        }

    async def obtener_lista_actual(self, token: str, banco: str):
        return self.lista_actual

    async def descargar_lista_guardada(self, token: str, id_version: int) -> bytes:
        return self.version_xlsx

    async def importar_archivo(self, token: str, banco: str, xlsx_bytes: bytes, descripcion=None, filename=""):
        self.ultima_importacion = {
            "token": token,
            "banco": banco,
            "xlsx_bytes": xlsx_bytes,
            "descripcion": descripcion,
            "filename": filename,
        }
        return self.respuesta_importacion


def test_xlsx_roundtrip_y_deduplicacion():
    xlsx = _crear_xlsx_custom("IdPersona ", [101, 202, 101, "abc", 303, "404"])
    unicos, duplicados, invalidas = extraer_id_personas_de_archivo(xlsx, "test.xlsx")
    assert unicos == [101, 202, 303, 404]
    assert duplicados == 1
    assert len(invalidas) == 1
    assert "Fila 5" in invalidas[0]

    generado = generar_xlsx_id_personas(unicos)
    with zipfile.ZipFile(io.BytesIO(generado)) as zf:
        assert "xl/worksheets/sheet1.xml" in zf.namelist()
    leidos, dup2, inv2 = extraer_id_personas_de_archivo(generado, "out.xlsx")
    assert leidos == unicos
    assert dup2 == 0
    assert inv2 == []


def test_xlsx_sin_columna_idpersona_falla():
    xlsx = _crear_xlsx_custom("DNI", [12345678])
    with pytest.raises(ValueError, match="IdPersona"):
        extraer_id_personas_de_archivo(xlsx, "malo.xlsx")


def test_csv_extrae_id_personas():
    csv_bytes = b"IdPersona;Otro\n15;x\n25;y\n15;z\n"
    unicos, duplicados, invalidas = extraer_id_personas_de_archivo(csv_bytes, "lista.csv")
    assert unicos == [15, 25]
    assert duplicados == 1
    assert invalidas == []


@pytest.mark.anyio
async def test_agregar_a_lista_actual_une_y_sube_xlsx():
    fake = FakeMonolitoClient()
    svc = FiltrosMasivosService(client=fake)

    req = AgregarRegistrosRequest(
        banco_destino="BAPRO",
        origen_base="ACTUAL",
        id_personas_agregar=[200, 300, 300, 400],
        descripcion=None,
    )
    res = await svc.agregar_registros(token="tok-123", req=req)

    assert res.ok is True
    assert res.total_base == 2
    assert res.duplicados_en_entrada == 1
    assert res.ya_existentes_en_base == 1
    assert res.nuevos_agregados == 2
    assert res.total_final_subido == 4
    assert res.id_version_nueva == 99

    assert fake.ultima_importacion is not None
    assert fake.ultima_importacion["banco"] == "BAPRO"
    assert fake.ultima_importacion["descripcion"] == "Lista base vigente"
    ids_subidos, _, _ = extraer_id_personas_de_archivo(
        fake.ultima_importacion["xlsx_bytes"], "subido.xlsx"
    )
    assert ids_subidos == [100, 200, 300, 400]


@pytest.mark.anyio
async def test_agregar_partiendo_de_version_guardada():
    fake = FakeMonolitoClient()
    svc = FiltrosMasivosService(client=fake)

    req = AgregarRegistrosRequest(
        banco_destino="ICBC",
        origen_base="VERSION",
        id_version_base=77,
        id_personas_agregar=[20, 40],
        descripcion="Copia ampliada",
    )
    res = await svc.agregar_registros(token="tok-123", req=req)

    assert res.ok is True
    assert res.total_base == 3
    assert res.ya_existentes_en_base == 1
    assert res.nuevos_agregados == 1
    assert res.total_final_subido == 4
    ids_subidos, _, _ = extraer_id_personas_de_archivo(
        fake.ultima_importacion["xlsx_bytes"], "subido.xlsx"
    )
    assert ids_subidos == [10, 20, 30, 40]
    assert fake.ultima_importacion["descripcion"] == "Copia ampliada"


def test_controller_requiere_token_y_parsea_excel(monkeypatch):
    app = FastAPI()
    app.include_router(fm_controller.router, prefix="/api/v1")
    client = TestClient(app)

    # Sin Authorization -> 401
    r_unauth = client.get("/api/v1/reportes/monolito/filtros-masivos/actual?banco=BAPRO")
    assert r_unauth.status_code == 401

    # Parsear Excel con token -> 200
    xlsx = generar_xlsx_id_personas([501, 502, 501])
    r_parse = client.post(
        "/api/v1/reportes/monolito/filtros-masivos/parsear-excel",
        headers={"Authorization": "Bearer 8515cefa-007f-489e-a9f0-89e993903b3c"},
        files={"archivo": ("nuevos.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert r_parse.status_code == 200
    body = r_parse.json()
    assert body["id_personas_unicos"] == [501, 502]
    assert body["duplicados_en_archivo"] == 1


def test_buscar_por_fecha_alta_valida_rango_y_incluye_inactivas(monkeypatch):
    with pytest.raises(ValueError, match="posterior"):
        BuscarPorFechaAltaRequest(
            fecha_desde=date(2026, 12, 10),
            fecha_hasta=date(2026, 12, 1),
        )

    class FakeCursor:
        def __init__(self):
            self.last_sql = ""
            self.last_params = None

        def execute(self, sql, params=None):
            self.last_sql = sql
            self.last_params = params

        def fetchall(self):
            return [
                (1001, "PEREZ", "ANA", "20111222", 1, "2026-11-25", 14, "CATALINAS"),
                (1002, "LOPEZ", "JUAN", "25333444", 0, "2026-11-24", 14, "CATALINAS"),
            ]

    class FakeConn:
        def __init__(self):
            self.cur = FakeCursor()

        def cursor(self):
            return self.cur

    from contextlib import contextmanager

    fake_conn = FakeConn()

    @contextmanager
    def _fake_connection():
        yield fake_conn

    monkeypatch.setattr(fm_fecha_alta.coopya_db_client, "_connection", _fake_connection)

    res = fm_fecha_alta.buscar_personas_por_fecha_alta(
        fecha_desde=date(2026, 11, 1),
        fecha_hasta=date(2026, 11, 30),
        tipo_ids=[14],
    )
    assert res.total == 2
    assert res.activas == 1
    assert res.inactivas == 1
    assert res.id_personas == [1001, 1002]
    assert res.muestra[0].estado == "ACTIVA"
    assert res.muestra[1].estado == "INACTIVA"
    assert "p.Tipo IN (?)" in fake_conn.cur.last_sql
    assert fake_conn.cur.last_params == [date(2026, 11, 1), date(2026, 12, 1), 14]


def test_buscar_por_oracle_prestamo_separa_no_sincronizadas(monkeypatch):
    from contextlib import contextmanager

    class FakeOracleCursor:
        def fetchall(self):
            return [
                (167048, "MANSILLA", "VANESA", "35759697", "2026-11-10", 53, "ASISTODO BAPRO CAJA 40"),
                (143994, "MORAN", "SANDRA", "18007337", "2026-11-19", 53, "ASISTODO BAPRO CAJA 40"),
                # Misma persona con segundo préstamo en el mismo rango -> debe deduplicarse
                (143994, "MORAN", "SANDRA", "18007337", "2026-11-02", 53, "ASISTODO BAPRO CAJA 40"),
                (167298, "RODRIGUEZ", "OSCAR", "12572718", "2026-11-28", 53, "ASISTODO BAPRO CAJA 40"),
            ]

    captured_oracle: dict = {}

    @contextmanager
    def _fake_oracle_cursor(sql, params=None, timeout_ms=20000):
        captured_oracle["sql"] = sql
        captured_oracle["params"] = params
        yield FakeOracleCursor()

    class FakeSqlCursor:
        def execute(self, sql, params=None):
            pass

        def fetchall(self):
            return [
                (167048, "MANSILLA", "VANESA", "35759697", 1, "2026-11-10", 53, "ASISTODO BAPRO CAJA 40"),
                (143994, "MORAN", "SANDRA", "18007337", 1, "2020-02-27", 53, "ASISTODO BAPRO CAJA 40"),
            ]

    class FakeSqlConn:
        def cursor(self):
            return FakeSqlCursor()

    @contextmanager
    def _fake_sql_conn():
        yield FakeSqlConn()

    monkeypatch.setattr(fm_fecha_alta.oracle_client, "enabled", True)
    monkeypatch.setattr(fm_fecha_alta.oracle_client, "cursor_consulta", _fake_oracle_cursor)
    monkeypatch.setattr(fm_fecha_alta.coopya_db_client, "_connection", _fake_sql_conn)

    res = fm_fecha_alta.buscar_personas_por_fecha_alta(
        fecha_desde=date(2026, 12, 1),
        fecha_hasta=date(2026, 12, 31),
        tipo_ids=[53],
        fuente="ORACLE_PRESTAMO",
        campo_fecha_oracle="VENCIMIENTO_CUOTA",
        numero_cuota=1,
        solo_cuotas_activas=True,
    )

    assert res.fuente == "ORACLE_PRESTAMO"
    assert res.campo_fecha_oracle == "VENCIMIENTO_CUOTA"
    assert res.numero_cuota == 1
    assert "prestaprod.prestamocuotas" in captured_oracle["sql"]
    assert "pc.idcuota = :numero_cuota" in captured_oracle["sql"]
    assert "pc.idestadocuota = 1" in captured_oracle["sql"]
    assert "pr.idestadoprestamo IN (14, 15)" in captured_oracle["sql"]
    assert captured_oracle["params"]["numero_cuota"] == 1
    assert res.total == 2
    assert res.activas == 2
    assert res.inactivas == 0
    assert res.id_personas == [167048, 143994]
    assert res.no_sincronizadas == 1
    assert res.id_personas_no_sincronizadas == [167298]
    assert res.muestra_no_sincronizadas[0].estado == "NO_SINCRONIZADA"


def test_armar_sql_oracle_soporta_todas_las_cuotas_y_fecha_alta():
    sql_todas, params_todas = fm_fecha_alta._armar_sql_oracle(
        fecha_desde=date(2026, 12, 1),
        fecha_hasta=date(2026, 12, 31),
        tipos_limpios=[],
        campo_fecha_oracle="VENCIMIENTO_CUOTA",
        numero_cuota=None,
        solo_cuotas_activas=False,
    )
    assert "pc.fechavto >= :fecha_desde" in sql_todas
    assert "idcuota = :numero_cuota" not in sql_todas
    assert "pc.idestadocuota = 1" not in sql_todas
    assert "numero_cuota" not in params_todas

    sql_alta, _ = fm_fecha_alta._armar_sql_oracle(
        fecha_desde=date(2026, 11, 1),
        fecha_hasta=date(2026, 11, 30),
        tipos_limpios=[53],
        campo_fecha_oracle="FECHA_ALTA",
        numero_cuota=None,
        solo_cuotas_activas=True,
    )
    assert "FROM prestaprod.prestamo pr" in sql_alta
    assert "pr.fechaalta >= :fecha_desde" in sql_alta
    assert "pr.idestadoprestamo IN (14, 15)" in sql_alta


def test_construir_fila_y_renderizar_xlsx_altas():
    from app.features.filtros_masivos.personas_sync_excel import (
        COLUMNAS_EXCEL_PERSONAS,
        construir_fila_persona_alta,
        renderizar_xlsx_altas,
    )

    fila = construir_fila_persona_alta(
        persona={
            "idpersona": 167298,
            "iddocumento_tipo": 1,
            "documento_nro": 12572718,
            "cuil": 20125727181,
            "apellido": "RODRIGUEZ",
            "nombre": "OSCAR",
            "fechanacimiento": date(1958, 5, 10),
            "idsexo": "M",
            "numeroente": "15000001",
            "idestadopersona": 1,
            "fechaalta": date(2026, 12, 4),
            "idtipopersona": 1,  # Debe mapear TipoJub a None
            "idcodigopostal": 1757,
            "remuneracion": 500000.0,
            "telefono_area": "011",
            "telefono_nro": "44445555",
        },
        prestamo={
            "idtipoprestamo": 57,
            "idtipoente": 1147,
            "idtablaprestamo": 1312,
            "idnumerodescuento": "3890100740000174672308",
            "fechaalta": date(2026, 12, 4),
        },
        bancos_por_codigo={"389": 4},
        codigos_asentamiento_por_cp={"1757": "642701004"},
    )

    assert len(COLUMNAS_EXCEL_PERSONAS) == 48
    assert fila["Sexo"] == 1
    assert fila["TipoJub"] is None
    assert fila["PlanId_CuotaSocial"] == 1
    assert fila["PlanId_ServEsp"] == 1312
    assert fila["Medio1_Tipo"] == 2
    assert fila["Medio1_Valor"] == "3890100740000174672308"
    assert fila["Medio1_Banco"] == 4
    assert fila["Medio1_Predeterminado"] == 1
    assert fila["CodigoAsentamiento"] == "642701004"

    xlsx_bytes = renderizar_xlsx_altas(
        [fila],
        planes_pendientes=[{"IdPersona": 167298, "Oracle_IdTablaPrestamo": 1312}],
    )
    with zipfile.ZipFile(io.BytesIO(xlsx_bytes)) as zf:
        assert "xl/worksheets/sheet1.xml" in zf.namelist()
        assert "xl/worksheets/sheet2.xml" in zf.namelist()


def test_controller_exportar_excel_altas(monkeypatch):
    app = FastAPI()
    app.include_router(fm_controller.router, prefix="/api/v1")
    client = TestClient(app)

    monkeypatch.setattr(
        fm_controller,
        "exportar_excel_altas_oracle",
        lambda ids: b"PK-FAKE-XLSX",
    )

    resp = client.post(
        "/api/v1/reportes/monolito/filtros-masivos/exportar-excel-altas",
        headers={"Authorization": "Bearer 8515cefa-007f-489e-a9f0-89e993903b3c"},
        json={"id_personas": [167298, 167299]},
    )
    assert resp.status_code == 200
    assert resp.content == b"PK-FAKE-XLSX"


