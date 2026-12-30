"""Pruebas del Reporte 08: Control Multiple Excel Catalinas."""

from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    CuotaMvOracle,
    LoteOracleInfo,
)
from app.features.reportes_extra.catalinas_control_multiple_service import (
    CatalinasControlMultipleRequest,
    CatalinasControlMultipleService,
    DatosOracle,
)
from app.features.reportes_extra.catalinas_control_simple_service import (
    evaluar_control_simple_catalinas,
)
from app.features.reportes_extra.catalinas_imputaciones_historial import (
    RegistrarImputacionesRequest,
    anular,
    cargar_vigentes,
    centavos,
    registrar,
)
from app.features.reportes_extra.catalinas_imputaciones_model import CatalinasImputacion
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


def _controlar(filas, cobros=(), cuotas=(), lotes=LOTES, registros=None, historial=(), **opciones):
    """Usa el calculo real con datos en memoria en lugar de Oracle."""
    datos = DatosOracle(
        lotes=list(lotes),
        cobros=list(cobros),
        cuotas=list(cuotas),
        registros_por_lote=dict(registros or {}),
    )
    servicio = CatalinasControlMultipleService(
        cargar_historial=lambda _dnis: list(historial), cargar_datos=lambda _desde, _dnis: datos
    )
    return servicio.controlar(CatalinasControlMultipleRequest(filas=filas, **opciones))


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
    assert not any(f.pago_a_confirmar for f in res.filas)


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


IMPUTACION = LoteOracleInfo(9, "202611", "2026-12-30")
MENSUAL = LoteOracleInfo(8, "202610", "2026-11-30")


def _pago(lote, reg, prestamo, cuota, importe, dni="20000001"):
    return CobroDetalleOracle(lote, reg, dni, 68, prestamo, 2, Decimal(importe), cuota, None)


def _registro(fila, prestamo, cuota, imputado, origen="CSV", pago=None):
    return CatalinasImputacion(
        operacion="op", origen=origen, vigente=True, archivo=fila.archivo, fila_excel=fila.fila_excel,
        fecha=fila.fecha, dni=fila.dni, importe_centavos=centavos(fila.importe), idprestamo=prestamo,
        haber_cuota=cuota, importe_imputado_centavos=centavos(imputado), usuario="operadora",
        idcobro=pago and pago.idcobro, idcobroreg=pago and pago.idcobroreg,
        creado_en=datetime(2026, 12, 30, 19, 0),
    )


@pytest.mark.parametrize("cuota_pagada", ["202401", "202605", "202612"])
def test_pago_que_coincide_no_se_propone_ni_se_da_por_cobrado(cuota_pagada):
    # Caso real del 30/12/2026: pago con haber de noviembre a una cuota vieja o futura.
    # Puede ser de esta fila o de un Excel que no se cargo: lo decide una persona.
    cuotas = [_cuota("20000001", 500, "202604", "1000")]
    fila = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    pago = _pago(9, 1, 500, cuota_pagada, "1000.00")
    res = _controlar([fila], [pago], cuotas, [*LOTES, IMPUTACION], {9: 83})
    (f,) = res.filas
    if cuota_pagada == "202605":  # La cuota del mes del Excel es la misma regla de siempre.
        # Se da por cobrada, pero el pago se ofrece para guardarlo en el historial.
        assert (f.grupo, f.pago_a_confirmar.idcobro) == ("COBRADO", 9)
        return
    assert (f.grupo, f.haber_imputacion_csv) == ("REVISAR", None)
    assert (f.pago_a_confirmar.idcobro, f.pago_a_confirmar.haber_cuota) == (9, cuota_pagada)
    assert "Puede estar ya pagada" in f.detalle_oracle and "2026-06" in f.detalle_oracle
    assert res.meses_sin_excel[0] == "2026-06" and res.meses_sin_excel[-1] == "2026-11"


def test_cobrado_dudoso_del_04_queda_a_confirmar():
    # El 04 lo da por cobrado: lote del mes siguiente, pero a una cuota anterior al Excel.
    fila = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    (f,) = _controlar([fila], [_pago(2, 1, 500, "202603", "1000.00")]).filas
    assert (f.grupo, f.pago_a_confirmar.haber_cuota) == ("REVISAR", "202603")


def test_descargar_e_imputar_no_vuelve_a_proponer_nada():
    cuotas = [_cuota("20000001", 500, f"2026{m:02}", "1000", m) for m in range(1, 9)]
    filas = [_fila("a.xlsx", n, "20000001", 1000, "2026-05-31") for n in (1, 2)] + [
        _fila("b.xlsx", 1, "20000001", 980, "2026-06-30")
    ]
    antes = [f for f in _controlar(filas, cuotas=cuotas).filas if f.grupo == "IMPUTABLE"]
    assert len(antes) == 3
    historial = [_registro(f, f.idprestamo, f.haber_imputacion_csv, 1000) for f in antes]

    # El CSV se descargo pero el lote no entro: ni esas filas ni sus cuotas se ofrecen de nuevo.
    otra = _fila("c.xlsx", 1, "20000001", 1000, "2026-07-31")
    en_camino = _controlar([*filas, otra], cuotas=cuotas, historial=historial).filas
    assert [f.grupo for f in en_camino] == ["REVISAR"] * 3 + ["IMPUTABLE"]
    assert all("No volver a imputar" in f.detalle_oracle for f in en_camino[:3])
    assert en_camino[3].haber_imputacion_csv not in {f.haber_imputacion_csv for f in antes}

    # El lote entro: quedan cobradas por el historial, no por coincidencia.
    pagos = [_pago(9, n, 500, f.haber_imputacion_csv, "1000.00") for n, f in enumerate(antes, 1)]
    impagas = [c for c in cuotas if c.periodohaber not in {f.haber_imputacion_csv for f in antes}]
    lotes = [*LOTES, IMPUTACION]
    despues = _controlar(filas, pagos, impagas, lotes, {9: 3}, historial).filas
    assert {(f.grupo, f.imputacion.en_oracle) for f in despues} == {("COBRADO", True)}


def test_pago_registrado_de_un_excel_que_no_se_cargo_no_tapa_otra_fila():
    # El peor caso: el pago era de noviembre de 2025, ese Excel no se carga y otra fila igual
    # quedaba como cobrada. Con el historial se sabe de quien es y la otra se puede imputar.
    noviembre = _fila("nov.xlsx", 3, "20000001", 1000, "2025-11-30")
    diciembre = _fila("dic.xlsx", 1, "20000001", 1000, "2025-12-31")
    pago = _pago(9, 1, 500, "202511", "1000.00")
    cuotas = [_cuota("20000001", 500, "202512", "1000")]
    datos = ([diciembre], [pago], cuotas, [*LOTES, IMPUTACION], {9: 83})
    assert _controlar(*datos).filas[0].grupo == "REVISAR"
    (f,) = _controlar(*datos, [_registro(noviembre, 500, "202511", 1000)]).filas
    assert (f.grupo, f.haber_imputacion_csv) == ("IMPUTABLE", "202512")


def test_imputacion_no_tapa_el_excel_del_mes_con_que_entro_el_lote():
    # El lote entro con haber 2026-11: sin historial tomaria la fila del Excel de noviembre.
    mayo = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    noviembre = _fila("nov.xlsx", 1, "20000001", 1000, "2026-11-30")
    pago = _pago(9, 1, 500, "202401", "1000.00")
    cuotas = [_cuota("20000001", 500, "202611", "1000")]
    res = _controlar(
        [mayo, noviembre], [pago], cuotas, [*LOTES, IMPUTACION], {9: 83},
        [_registro(mayo, 500, "202401", 1000)],
    )
    assert [(f.archivo, f.grupo) for f in res.filas] == [
        ("mayo.xlsx", "COBRADO"), ("nov.xlsx", "IMPUTABLE"),
    ]


def test_guardar_una_cobrada_evita_que_un_excel_posterior_tome_su_pago():
    junio = _fila("junio.xlsx", 1, "20000001", 1000, "2026-06-30")
    noviembre = _fila("nov.xlsx", 1, "20000001", 1000, "2026-11-30")
    pago = _pago(9, 1, 500, "202606", "1000.00")
    cuotas = [_cuota("20000001", 500, "202611", "1000")]
    lotes = [*LOTES, IMPUTACION]
    (sola,) = _controlar([junio], [pago], cuotas, lotes, {9: 83}).filas
    assert (sola.grupo, sola.pago_a_confirmar.idcobroreg) == ("COBRADO", 1)
    guardada = _registro(junio, 500, "202606", 1000, "CONFIRMADA", pago)
    res = _controlar([junio, noviembre], [pago], cuotas, lotes, {9: 83}, [guardada]).filas
    assert [f.grupo for f in res] == ["COBRADO", "IMPUTABLE"]


def test_confirmar_y_descartar_un_pago():
    cuotas = [_cuota("20000001", 500, "202604", "1000")]
    fila = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    pago = _pago(9, 1, 500, "202401", "1000.00")
    datos = ([fila], [pago], cuotas, [*LOTES, IMPUTACION], {9: 83})
    confirmada = _registro(fila, 500, "202401", 1000, "CONFIRMADA", pago)
    assert _controlar(*datos, [confirmada]).filas[0].grupo == "COBRADO"
    descartada = _registro(fila, 500, "202401", 1000, "DESCARTADA", pago)
    (f,) = _controlar(*datos, [descartada]).filas
    assert (f.grupo, f.haber_imputacion_csv) == ("IMPUTABLE", "202604")
    # Se informa el descarte para poder deshacerlo si fue un error.
    assert (f.imputacion.origen, f.imputacion.operacion) == ("DESCARTADA", "op")


def test_historial_reconoce_un_excel_renombrado_y_cuenta_filas_iguales():
    filas = [_fila("nuevo nombre.xlsx", n, "20000001", 1000, "2026-05-31") for n in (1, 2)]
    registro = _registro(_fila("original.xlsx", 9, "20000001", 1000, "2026-05-31"), 500, "202604", 1000)
    cuotas = [_cuota("20000001", 500, p, "1000", n) for n, p in enumerate(["202604", "202605"], 1)]
    res = _controlar(filas, cuotas=cuotas, historial=[registro])
    assert [f.haber_imputacion_csv for f in res.filas] == [None, "202605"]


@pytest.fixture
def db():
    motor = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    CatalinasImputacion.__table__.create(motor)
    with sessionmaker(bind=motor)() as sesion:
        yield sesion
    motor.dispose()


def _pedido(origen="CSV", **cambios):
    fila = {
        "archivo": "a.xlsx", "fila_excel": 1, "fecha": "2026-05-31", "dni": "20000001",
        "importe": 1000.1, "idprestamo": 500, "haber_cuota": "202604", "importe_imputado": 1000.1,
    } | cambios
    return RegistrarImputacionesRequest(origen=origen, filas=[fila])


def test_la_base_impide_registrar_dos_veces_y_anular_lo_libera(db):
    alta = registrar(db, _pedido(), "operadora")
    for repetido in (_pedido(haber_cuota="202605"), _pedido(fila_excel=2)):  # misma fila, misma cuota
        with pytest.raises(HTTPException) as error:
            registrar(db, repetido, "otra")
        assert error.value.status_code == 409
    (guardado,) = cargar_vigentes(db, ["20000001"])
    assert (guardado.importe_centavos, guardado.usuario) == (100010, "operadora")
    assert anular(db, alta.operacion, "supervisora") == 1
    assert cargar_vigentes(db, ["20000001"]) == []
    registrar(db, _pedido(), "operadora")
    with pytest.raises(HTTPException) as error:
        anular(db, alta.operacion, "otra")
    assert error.value.status_code == 404


def test_registro_exige_sesion_y_datos_completos():
    ruta = "/api/v1/reportes-extra/catalinas-control-multiple/imputaciones"
    cuerpo = _pedido().model_dump(mode="json")
    assert TestClient(app).post(ruta, json=cuerpo).status_code == 401
    assert TestClient(app).post(f"{ruta}/x/anular").status_code == 401
    with pytest.raises(ValidationError):
        _pedido("CONFIRMADA")
    with pytest.raises(ValidationError):
        _pedido("CSV", haber_cuota=None)


def test_haber_estricto_tampoco_propone_lo_ya_pagado():
    cuotas = [_cuota("20000001", 500, "202604", "1000")]
    fila = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    pago = _pago(9, 1, 500, "202605", "1000.00")
    (res,) = _controlar(
        [fila], [pago], cuotas, [*LOTES, IMPUTACION], {9: 83}, haber_estricto=True
    ).filas
    assert (res.grupo, res.haber_imputacion_csv) == ("REVISAR", None)
    assert "Puede estar ya pagada" in res.detalle_oracle


def test_pago_de_una_rendicion_mensual_frena_solo_si_fue_a_otra_cuota():
    cuotas = [_cuota("20000001", 500, "202604", "1000")]
    fila = _fila("mayo.xlsx", 1, "20000001", 1000, "2026-05-31")
    casos = {"202401": "REVISAR", "202610": "IMPUTABLE"}
    for cuota, grupo in casos.items():
        (res,) = _controlar(
            [fila], [_pago(8, 1, 500, cuota, "1000.00")], cuotas, [*LOTES, MENSUAL], {8: 2900}
        ).filas
        assert res.grupo == grupo


def test_un_pago_anterior_al_excel_no_cubre_la_fila():
    cuotas = [_cuota("20000001", 500, "202604", "1000")]
    fila = _fila("julio.xlsx", 1, "20000001", 1000, "2026-07-31")
    viejo = LoteOracleInfo(7, "202611", "2026-06-10")
    (res,) = _controlar([fila], [_pago(7, 1, 500, "202401", "1000.00")], cuotas, [viejo], {7: 5}).filas
    assert res.grupo == "IMPUTABLE"


def test_partes_con_la_cuota_ya_pagada_entera_no_se_imputan():
    # 9.900 seria flexible para el 501, pero con 5.100 ya se pago una cuota de 15.000 del 500.
    cuotas = [_cuota("20000001", 500, "202604", "15000"), _cuota("20000001", 501, "202604", "10000")]
    filas = [
        _fila("abril.xlsx", 1, "20000001", 9900, "2026-04-30"),
        _fila("mayo.xlsx", 1, "20000001", 5100, "2026-05-31"),
    ]
    pago = _pago(9, 1, 500, "202603", "15000.00")
    for f in _controlar(filas, [pago], cuotas, [*LOTES, IMPUTACION], {9: 83}).filas:
        assert (f.grupo, f.haber_imputacion_csv) == ("REVISAR", None)
        assert "pueden estar ya pagadas" in f.aviso.texto


def test_las_consultas_del_historial_son_validas_en_sql_server():
    """SQLite acepta `vigente IS 1`; SQL Server, que es lo que hay en Produccion, no."""
    consultas = []

    class SesionFalsa:
        def scalars(self, consulta):
            consultas.append(str(consulta.compile(dialect=mssql.dialect())))
            return []

    cargar_vigentes(SesionFalsa(), ["1"])
    with pytest.raises(HTTPException):
        anular(SesionFalsa(), "x", "operadora")
    assert len(consultas) == 2
    assert all("vigente = 1" in c and " IS 1" not in c for c in consultas)


def test_las_decisiones_a_mano_se_deshacen_de_a_una_y_el_csv_entero(db):
    def dos(origen, dni):
        filas = [
            _pedido(
                origen, dni=dni, fila_excel=n, haber_cuota=f"20260{n}", archivo=f"{origen}.xlsx",
                **({} if origen == "CSV" else {"idcobro": 9, "idcobroreg": n}),
            ).filas[0]
            for n in (1, 2)
        ]
        return registrar(db, RegistrarImputacionesRequest(origen=origen, filas=filas), "operadora")

    dos("CONFIRMADA", "1")
    primera, segunda = cargar_vigentes(db, ["1"])
    assert anular(db, primera.operacion, "operadora") == 1
    assert cargar_vigentes(db, ["1"]) == [segunda]
    assert anular(db, dos("CSV", "2").operacion, "operadora") == 2
