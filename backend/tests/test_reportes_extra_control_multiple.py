"""Pruebas del Reporte 08: Control Multiple Excel Catalinas."""

from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    CuotaMvOracle,
    LoteOracleInfo,
)
from app.features.reportes_extra.catalinas_control_multiple_service import (
    CatalinasControlMultipleRequest,
    CatalinasControlMultipleService,
)
from app.features.reportes_extra.catalinas_control_simple_service import (
    evaluar_control_simple_catalinas,
)
from app.features.reportes_extra.catalinas_schemas import CatalinasExcelFilaInput
from main import app

LOTES = [
    LoteOracleInfo(1, "202605", "2026-06-05"),
    LoteOracleInfo(2, "202606", "2026-07-05"),
]


def _fila(archivo, fila, dni, importe, fecha):
    return CatalinasExcelFilaInput(
        archivo=archivo, fila_excel=fila, dni=dni, importe=importe, fecha=fecha
    )


def _cuota(dni, prestamo, periodo, importe, n=1):
    valor = Decimal(importe)
    return CuotaMvOracle(dni, "PERSONA", prestamo, "ACT LIQUIDADO", valor, n, periodo, valor)


class ControlSimpleFalso:
    """Usa el calculo real del Reporte 04 con datos en memoria en lugar de Oracle."""

    def __init__(self, cobros=(), cuotas=()):
        self.cobros, self.cuotas = list(cobros), list(cuotas)

    def controlar_excel(self, req):
        return evaluar_control_simple_catalinas(
            req.filas,
            LOTES,
            self.cobros,
            haber_estricto=req.haber_estricto,
            usar_margen_flexible=req.usar_margen_flexible,
            tolerancia_pct=req.tolerancia_pct,
            cuotas_oracle=self.cuotas,
        )


def _controlar(filas, cobros=(), cuotas=()):
    servicio = CatalinasControlMultipleService(
        ControlSimpleFalso(cobros, cuotas), cargar_cuotas=lambda _dnis: list(cuotas)
    )
    return servicio.controlar(CatalinasControlMultipleRequest(filas=filas))


def test_un_mismo_pago_no_cubre_filas_de_dos_archivos():
    # Cuota de mayo cobrada en el lote de junio: controlados por separado, los dos la toman.
    cobros = [CobroDetalleOracle(2, 1, "20000001", 68, 500, 2, Decimal("1000.00"), "202605", None)]
    mayo = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    junio = _fila("junio.xlsx", 1, "20000001", 1000, "2026-06-30")
    assert _controlar([mayo], cobros).filas[0].grupo == "COBRADO"
    assert _controlar([junio], cobros).filas[0].grupo == "COBRADO"
    res = _controlar([mayo, junio], cobros)
    assert {(f.archivo, f.grupo) for f in res.filas} == {
        ("mayo.xlsx", "REVISAR"),
        ("junio.xlsx", "COBRADO"),
    }


def test_no_repite_cuota_entre_archivos_y_conserva_archivo_y_fila():
    cuotas = [_cuota("20000001", 500, "202604", "1000"), _cuota("20000001", 500, "202605", "1000", 2)]
    filas = [
        _fila("b_junio.xlsx", 1, "20000001", 1000, "2026-06-30"),
        _fila("a_mayo.xlsx", 1, "20000001", 1000, "2026-05-31"),
        _fila("a_mayo.xlsx", 7, "20000009", 50, "2026-05-31"),
    ]
    res = _controlar(filas, cuotas=cuotas)
    por_fila = {(f.archivo, f.fila_excel): f for f in res.filas}
    assert set(por_fila) == {(f.archivo, f.fila_excel) for f in filas}
    # El haber mas viejo se resuelve primero, sin importar el orden de carga.
    assert por_fila[("a_mayo.xlsx", 1)].haber_imputacion_csv == "202604"
    assert por_fila[("b_junio.xlsx", 1)].haber_imputacion_csv == "202605"
    assert por_fila[("a_mayo.xlsx", 7)].grupo == "REVISAR"


def test_separa_exacto_flexible_y_revisar_y_los_totales_cierran():
    cuotas = [
        _cuota("20000001", 500, "202606", "1000"),
        _cuota("20000002", 501, "202606", "10000"),
        _cuota("20000003", 502, "202606", "50000"),
    ]
    filas = [
        _fila("a.xlsx", 1, "20000001", 1000, "2026-06-30"),
        _fila("a.xlsx", 2, "20000002", 9800, "2026-06-30"),
        _fila("b.xlsx", 1, "20000003", 100, "2026-06-30"),
    ]
    res = _controlar(filas, cuotas=cuotas)
    assert [f.grupo for f in res.filas] == ["IMPUTABLE", "IMPUTABLE", "REVISAR"]
    total = res.resumen
    assert (total.imputable_exacto.cantidad, total.imputable_exacto.importe_csv) == (1, 1000)
    assert (total.imputable_flexible.cantidad, total.imputable_flexible.importe) == (1, 9800)
    assert total.imputable_flexible.importe_csv == 10000
    assert (total.revisar.cantidad, total.revisar.importe) == (1, 100)
    assert sum(a.total.importe for a in res.archivos) == total.total.importe == 10900
    assert [a.archivo for a in res.archivos] == ["a.xlsx", "b.xlsx"]


def test_posible_reenvio_va_a_revisar_y_repetidas_en_un_archivo_no():
    cuotas = [_cuota("20000001", 500, p, "1000", n) for n, p in enumerate(["202604", "202605"], 1)]
    mismo = [_fila("a.xlsx", n, "20000001", 1000, "2026-06-30") for n in (1, 2)]
    assert [f.grupo for f in _controlar(mismo, cuotas=cuotas).filas] == ["IMPUTABLE", "IMPUTABLE"]

    reenvio = [mismo[0], _fila("b.xlsx", 1, "20000001", 1000, "2026-06-30")]
    for f in _controlar(reenvio, cuotas=cuotas).filas:
        assert (f.grupo, f.posible_reenvio, f.haber_imputacion_csv) == ("REVISAR", True, None)
        assert "Posible reenvío" in f.detalle_oracle


def test_con_un_solo_archivo_da_lo_mismo_que_el_reporte_04():
    cuotas = [_cuota("20000001", 500, "202604", "1000"), _cuota("20000001", 500, "202605", "1000", 2)]
    # Fechas desordenadas dentro del archivo: se respeta el orden de las filas.
    filas = [
        _fila("a.xlsx", 3, "20000001", 1000, "2026-06-30"),
        _fila("a.xlsx", 5, "20000001", 1000, "2026-05-31"),
    ]
    simple = evaluar_control_simple_catalinas(
        filas, LOTES, [], usar_margen_flexible=True, tolerancia_pct=0.05, cuotas_oracle=cuotas
    )
    multiple = _controlar(filas, cuotas=cuotas)
    campos = set(simple.filas[0].model_dump())
    assert [f.model_dump(include=campos) for f in multiple.filas] == [
        f.model_dump() for f in simple.filas
    ]


def test_rechaza_filas_duplicadas_del_mismo_archivo():
    fila = _fila("a.xlsx", 1, "20000001", 1000, "2026-06-30")
    with pytest.raises(ValidationError):
        CatalinasControlMultipleRequest(filas=[fila, fila])


def test_la_consulta_exige_sesion():
    fila = _fila("a.xlsx", 1, "20000001", 1000, "2026-06-30").model_dump()
    res = TestClient(app).post(
        "/api/v1/reportes-extra/catalinas-control-multiple", json={"filas": [fila]}
    )
    assert res.status_code == 401


def test_avisa_cuando_el_resto_llego_en_otro_mes():
    # Debe 10.000: rinden 6.000 y al mes siguiente 4.000. Ninguna parte alcanza sola.
    cuotas = [_cuota("20000001", 500, "202605", "10000")]
    filas = [
        _fila("mayo.xlsx", 4, "20000001", 6000, "2026-05-31"),
        _fila("junio.xlsx", 9, "20000001", 4000, "2026-06-30"),
    ]
    mayo, junio = _controlar(filas, cuotas=cuotas).filas
    for fila, otra in ((mayo, 'fila 9 de "junio.xlsx"'), (junio, 'fila 4 de "mayo.xlsx"')):
        assert fila.grupo == "REVISAR"
        assert fila.aviso.tipo == "COMPLETA_CUOTA"
        assert otra in fila.aviso.texto
        assert fila.aviso.cuota_disponible == "202605"
    assert mayo.aviso.numero_grupo == junio.aviso.numero_grupo


def test_resto_de_una_fila_flexible_avisa_que_no_se_impute_dos_veces():
    cuotas = [_cuota("20000001", 500, "202605", "25000")]
    filas = [
        _fila("mayo.xlsx", 1, "20000001", 24500, "2026-05-31"),
        _fila("junio.xlsx", 1, "20000001", 500, "2026-06-30"),
    ]
    mayo, junio = _controlar(filas, cuotas=cuotas).filas
    assert (mayo.grupo, mayo.importe_imputacion_csv) == ("IMPUTABLE", 25000)
    assert junio.grupo == "REVISAR"
    assert "no imputar el resto aparte" in mayo.aviso.texto
    assert "no imputar esta aparte" in junio.aviso.texto
    assert junio.aviso.cuota_disponible is None


def test_resto_que_no_llego_queda_pendiente_y_no_cambia_el_csv():
    cuotas = [_cuota("20000001", 500, "202605", "25000")]
    (fila,) = _controlar([_fila("mayo.xlsx", 1, "20000001", 24500, "2026-05-31")], cuotas=cuotas).filas
    assert (fila.grupo, fila.haber_imputacion_csv) == ("IMPUTABLE", "202605")
    assert (fila.aviso.tipo, fila.aviso.falta) == ("RESTO_PENDIENTE", 500)
    assert "próxima rendición" in fila.aviso.texto


def test_cuota_cobrada_en_parte_queda_pendiente_por_su_saldo():
    cobros = [CobroDetalleOracle(1, 1, "20000001", 68, 500, 2, Decimal("24500.00"), "202605", None)]
    cuotas = [
        CuotaMvOracle(
            "20000001", "PERSONA", 500, "ACT LIQUIDADO", Decimal("25000"), 1, "202605", Decimal("500")
        )
    ]
    mayo = _fila("mayo.xlsx", 1, "20000001", 24500, "2026-05-31")
    (sola,) = _controlar([mayo], cobros, cuotas).filas
    assert sola.grupo == "COBRADO"
    assert (sola.aviso.tipo, sola.aviso.falta) == ("RESTO_PENDIENTE", 500)

    # Cuando llega el resto exacto, es imputable y ya no hay nada pendiente.
    junio = _fila("junio.xlsx", 1, "20000001", 500, "2026-06-30")
    mayo_res, junio_res = _controlar([mayo, junio], cobros, cuotas).filas
    assert mayo_res.aviso is None
    assert (junio_res.grupo, junio_res.importe_imputacion_csv) == ("IMPUTABLE", 500)


def test_misma_diferencia_en_varios_meses_se_avisa_como_repetida():
    cuotas = [_cuota("20000001", 500, f"20260{n}", "1200", n) for n in (4, 5, 6)]
    filas = [
        _fila("a.xlsx", 1, "20000001", 1150, "2026-04-30"),
        _fila("b.xlsx", 1, "20000001", 1150, "2026-05-31"),
        _fila("c.xlsx", 1, "20000001", 1150, "2026-06-30"),
    ]
    res = _controlar(filas, cuotas=cuotas)
    assert [f.aviso.tipo for f in res.filas] == ["DIFERENCIA_REPETIDA"] * 3


def test_avisa_si_una_parte_va_en_el_csv_a_otro_prestamo():
    # 9.900 es flexible para el 501 (10.000) pero con 5.100 completa la cuota del 500 (15.000).
    cuotas = [_cuota("20000001", 500, "202604", "15000"), _cuota("20000001", 501, "202604", "10000")]
    filas = [
        _fila("abril.xlsx", 1, "20000001", 9900, "2026-04-30"),
        _fila("mayo.xlsx", 1, "20000001", 5100, "2026-05-31"),
    ]
    abril, mayo = _controlar(filas, cuotas=cuotas).filas
    assert (abril.grupo, abril.idprestamo) == ("IMPUTABLE", 501)
    for fila in (abril, mayo):
        assert fila.aviso.idprestamo == 500
        assert "va en el CSV al préstamo #501" in fila.aviso.texto


def test_no_junta_filas_de_personas_distintas_ni_cuotas_enteras():
    cuotas = [
        _cuota("20000001", 500, "202504", "10000"),
        _cuota("20000001", 502, "202504", "6000"),
        _cuota("20000002", 501, "202504", "10000"),
    ]
    filas = [
        _fila("a.xlsx", 1, "20000001", 6000, "2026-05-31"),
        _fila("a.xlsx", 2, "20000001", 4000, "2026-05-31"),
        _fila("a.xlsx", 3, "20000002", 3000, "2026-05-31"),
        _fila("a.xlsx", 4, "20000001", 7000, "2026-05-31"),
    ]
    assert all(f.aviso is None for f in _controlar(filas, cuotas=cuotas).filas)
