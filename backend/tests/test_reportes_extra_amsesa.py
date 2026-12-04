import io
import pytest
import xlsxwriter
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.features.reportes_extra import controller as re_controller
from app.features.reportes_extra.amsesa_personas_schemas import AmsesaBuscarPersonasRequest
from app.features.reportes_extra.amsesa_personas_service import (
    AmsesaPersonasService,
    parsear_archivo_amsesa,
)


def _crear_xlsx(encabezado: str, valores: list) -> bytes:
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


class FakeOracleAmsesa:
    def __init__(self, filas):
        self.filas = filas
        self.calls = []

    def ejecutar_consulta(self, sql, params=None, *, timeout_ms=None):
        self.calls.append((sql, params))
        return [], self.filas


def test_parsear_excel_amsesa_documento_y_idsocio():
    xlsx_doc = _crear_xlsx("documento_nro", [20111222, "25.333.444", 20111222, "abc"])
    res_doc = parsear_archivo_amsesa(xlsx_doc, "amsesa.xlsx", "documento_nro")
    assert res_doc.columna_requerida == "documento_nro"
    assert res_doc.valores_unicos == ["20111222", "25333444"]
    assert res_doc.duplicados_en_archivo == 1
    assert len(res_doc.filas_invalidas) == 1

    # Modo idsocio exige exactamente columna 'idsocio'
    with pytest.raises(Exception) as exc_info:
        parsear_archivo_amsesa(_crear_xlsx("nro_socio", [100]), "bad.xlsx", "idsocio")
    assert "idsocio" in str(exc_info.value.detail)

    res_socio = parsear_archivo_amsesa(_crear_xlsx("idsocio", [100, 200]), "ok.xlsx", "idsocio")
    assert res_socio.valores_unicos == ["100", "200"]


def test_buscar_amsesa_clasifica_normales_repetidos_y_no_encontrados():
    fake_oracle = FakeOracleAmsesa(
        [
            ("20111222", 5001, None, "20111222", "20201112221", "PEREZ", "ANA", "1980-01-01", "2020-05-01", None, 1, "a@x.com", "112233"),
            ("25333444", 6001, None, "25333444", "27253334442", "GOMEZ", "LUIS", None, "2021-01-10", None, 1, None, None),
            ("25333444", 6002, None, "25333444", "27253334442", "GOMEZ", "LUIS ALBERTO", None, "2022-03-15", None, 2, None, None),
        ]
    )
    svc = AmsesaPersonasService(oracle=fake_oracle)
    res = svc.buscar(
        AmsesaBuscarPersonasRequest(
            modo="documento_nro",
            valores=["20111222", "25333444", "99999999"],
        )
    )

    assert res.resumen.total_buscados == 3
    assert res.resumen.normales_filas == 1
    assert res.resumen.repetidos_filas == 2
    assert res.resumen.repetidos_claves == 1
    assert res.resumen.no_encontrados == 1
    assert res.normales[0].id_persona == 5001
    assert [r.id_persona for r in res.repetidos] == [6001, 6002]
    assert res.no_encontrados[0].valor_buscado == "99999999"
    assert "prestaprod.persona" in fake_oracle.calls[0][0]


def test_buscar_amsesa_por_idsocio_usa_cooprod_socio():
    fake_oracle = FakeOracleAmsesa(
        [
            ("777", 8888, 777, "30123456", "20301234561", "ROJAS", "MARIA", None, "2019-08-01", None, 1, None, None),
        ]
    )
    svc = AmsesaPersonasService(oracle=fake_oracle)
    res = svc.buscar(AmsesaBuscarPersonasRequest(modo="idsocio", valores=["777", "888"]))

    assert "cooprod.socio" in fake_oracle.calls[0][0]
    assert res.normales[0].idsocio == 777
    assert res.normales[0].id_persona == 8888
    assert res.no_encontrados[0].valor_buscado == "888"


def test_endpoint_parsear_excel_amsesa():
    app = FastAPI()
    app.include_router(re_controller.router, prefix="/api/v1")
    client = TestClient(app)

    xlsx = _crear_xlsx("documento_nro", [30111222, 30222333])
    resp = client.post(
        "/api/v1/reportes-extra/amsesa-personas/parsear-excel?modo=documento_nro",
        files={"archivo": ("amsesa.xlsx", xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert resp.status_code == 200
    assert resp.json()["valores_unicos"] == ["30111222", "30222333"]
