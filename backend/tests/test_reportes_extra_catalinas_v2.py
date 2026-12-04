"""Pruebas unitarias de comportamiento para Reportes Extra Catalinas 02 (Cartera) y 03 (Simulador)."""

from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.features.reportes_extra.catalinas_cartera_service import (
    _asignar_errores_menos_uno,
    clasificar_diagnostico_prestamo,
    clasificar_estado_cuota,
)
from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    CuotaMvOracle,
    LoteOracleInfo,
    simular_conciliacion_catalinas,
)
from app.features.reportes_extra.catalinas_control_simple_service import (
    evaluar_control_simple_catalinas,
)
from app.features.reportes_extra.catalinas_lotes_service import (
    CatalinasLotesRequest,
    construir_auditoria_lotes,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasCarteraRequest,
    CatalinasConciliacionRequest,
    CatalinasExcelFilaInput,
)


def _fila(
    dni: str,
    importe: float,
    fecha: str = "2026-08-31",
    fila_excel: int = 1,
    archivo: str = "AGO26.xlsx",
    nombre: str = "PERSONA PRUEBA",
) -> CatalinasExcelFilaInput:
    return CatalinasExcelFilaInput(
        archivo=archivo,
        fila_excel=fila_excel,
        dni=dni,
        nombre=nombre,
        importe=importe,
        fecha=fecha,
        prestador="CATALINAS CAPITAL M.",
    )


def test_simulador_reproduce_los_4_escenarios_reales_y_cuadra_al_centavo():
    """Valida duplicados 1-a-1 (haber+mora), faltante, saldado y digitos invertidos."""
    lotes = [LoteOracleInfo(idcobro=370725, periodo_haber="202607", fecha_recepcion="2026-08-31")]
    cobros = [
        CobroDetalleOracle(370725, 2779, "28690479", 68, 328748, 2, Decimal("2541.30"), "202309", None),
        CobroDetalleOracle(370725, 2878, "28690479", 68, 328748, 3, Decimal("2541.30"), "202309", "CUOTA INEXISTENTE"),
        CobroDetalleOracle(370725, 2780, "28690479", 68, 328747, 2, Decimal("2672.10"), "202403", None),
        CobroDetalleOracle(370725, 2251, "34776005", -1, None, 3, Decimal("4825.33"), "202607", None),
        CobroDetalleOracle(370725, 2791, "22145966", -1, None, 3, Decimal("58262.04"), "202607", None),
    ]
    cuotas_mv = [
        CuotaMvOracle("28690479", "DELGADO ANA LAURA", 328748, "ACT LIQUIDADO", Decimal("2541.30"), 9, "202310", Decimal("906.30")),
        CuotaMvOracle("28690479", "DELGADO ANA LAURA", 328748, "ACT LIQUIDADO", Decimal("2541.30"), 10, "202311", Decimal("2541.30")),
        CuotaMvOracle("28690479", "DELGADO ANA LAURA", 328747, "ACT LIQUIDADO", Decimal("2672.10"), 11, "202406", Decimal("2672.10")),
        CuotaMvOracle("28690479", "DELGADO ANA LAURA", 328747, "ACT LIQUIDADO", Decimal("2672.10"), 12, "202407", Decimal("2672.10")),
        CuotaMvOracle("34776005", "MONTENEGRO", 335563, "SALDADO", Decimal("4825.33"), 1, "202401", Decimal("0.00")),
        CuotaMvOracle("34776005", "MONTENEGRO", 337635, "ACT LIQUIDADO", Decimal("7052.40"), 10, "202510", Decimal("7052.40")),
        CuotaMvOracle("22145966", "PEREZ MARIA", 337410, "ACT LIQUIDADO", Decimal("58626.04"), 2, "202502", Decimal("44738.96")),
        CuotaMvOracle("22145966", "PEREZ MARIA", 337410, "ACT LIQUIDADO", Decimal("58626.04"), 3, "202503", Decimal("58626.04")),
    ]
    filas = [
        _fila("28690479", 2541.30, fila_excel=2),
        _fila("28690479", 2541.30, fila_excel=3),
        _fila("28690479", 2672.10, fila_excel=4),
        _fila("28690479", 2672.10, fila_excel=5),
        _fila("34776005", 4825.33, fila_excel=8),
        _fila("22145966", 58262.04, fila_excel=13),
    ]

    lotes_det, resumen, resultados, _ = simular_conciliacion_catalinas(
        filas, lotes, cobros, cuotas_mv, tolerancia_pct=0.05
    )

    assert len(lotes_det) == 1 and lotes_det[0].idcobro == 370725
    by_row = {r.fila_excel: r for r in resultados}

    assert by_row[2].categoria == "IMPUTADO_ORACLE"
    assert by_row[3].categoria == "FALTA_IMPUTAR"
    assert by_row[3].estado_cobrodetalle == "ERROR 68: CUOTA INEXISTENTE"
    assert by_row[3].cuota_asignada_periodo == "2023-10 + 2023-11"

    assert by_row[4].categoria == "IMPUTADO_ORACLE"
    assert by_row[5].categoria == "FALTA_IMPUTAR"
    assert by_row[5].estado_cobrodetalle == "NO INGRESADO EN LOTE"
    assert by_row[5].cuota_asignada_periodo == "2024-06"

    assert by_row[8].categoria == "SOBRANTE_SALDADO"
    assert by_row[8].idprestamo == 335563
    assert "#337635" in by_row[8].observacion

    assert by_row[13].categoria == "FALTA_IMPUTAR"
    assert by_row[13].idprestamo == 337410
    assert by_row[13].estado_cobrodetalle == "ERROR -1"

    suma_desglose = round(
        resumen.importe_imputado_oracle
        + resumen.importe_falta_imputar_deuda
        + resumen.importe_sobrante_saldado
        + resumen.importe_sobrante_post_simulacion
        + resumen.importe_sin_prestamo,
        2,
    )
    assert suma_desglose == resumen.total_importe_excel
    assert round(resumen.saldo_mv_inicial_dnis - resumen.importe_falta_imputar_deuda, 2) == resumen.saldo_mv_residual_dnis


def test_simulador_no_infiere_redistribuciones_entre_prestamos_distintos():
    """Solo empareja APLICADO 1 a 1 por importe exacto sin inferir redistribuciones."""
    lotes = [
        LoteOracleInfo(idcobro=367431, periodo_haber="202505", fecha_recepcion="2025-06-27"),
        LoteOracleInfo(idcobro=367432, periodo_haber="202505", fecha_recepcion="2025-06-27"),
    ]
    cobros = [
        CobroDetalleOracle(367431, 1, "28796114", 68, 334639, 2, Decimal("2227.07"), "202505", None),
        CobroDetalleOracle(367431, 2, "28796114", 68, 334639, 3, Decimal("2227.07"), "202505", "CUOTA INEXISTENTE"),
        CobroDetalleOracle(367432, 10, "28796114", 68, 331017, 2, Decimal("2647.74"), "202409", None),
        CobroDetalleOracle(367432, 14, "28796114", 68, 334639, 2, Decimal("2227.07"), "202409", None),
    ]
    cuotas_mv = [
        CuotaMvOracle("28796114", "SARDI DAVID", 334639, "ACT LIQUIDADO", Decimal("2227.07"), 1, "202505", Decimal("0.00")),
        CuotaMvOracle("28796114", "SARDI DAVID", 331017, "ACT LIQUIDADO", Decimal("2647.74"), 1, "202409", Decimal("0.00")),
    ]
    filas = [_fila("28796114", 2227.07, fecha="2025-05-30", fila_excel=304 + i) for i in range(3)]

    _, resumen, resultados, _ = simular_conciliacion_catalinas(
        filas, lotes, cobros, cuotas_mv
    )

    assert resumen.imputadas_oracle == 2
    assert resumen.importe_imputado_oracle == 4454.14
    assert resumen.sobrante_saldado == 1
    assert resumen.importe_sobrante_saldado == 2227.07
    assert [r.categoria for r in resultados] == [
        "IMPUTADO_ORACLE",
        "IMPUTADO_ORACLE",
        "SOBRANTE_SALDADO",
    ]


def test_simulador_aplica_tolerancia_al_buscar_cobros_ya_aplicados_caso_murgia():
    """Diferencias de centavos ($98981.40 Excel vs $98981.14 Oracle) deben matchear APLICADO con tolerancia."""
    lotes = [LoteOracleInfo(idcobro=367432, periodo_haber="202505", fecha_recepcion="2025-06-27")]
    cobros = [
        CobroDetalleOracle(367432, 1, "20397430", 68, 339921, 2, Decimal("98981.14"), "202505", None),
    ]
    cuotas_mv = [
        CuotaMvOracle("20397430", "MURGIA ENZO", 339921, "ACT LIQUIDADO", Decimal("98981.14"), 14, "202602", Decimal("98981.14")),
    ]
    filas = [_fila("20397430", 98981.40, fecha="2025-05-30", fila_excel=213)]

    _, res_con_tol, filas_tol, _ = simular_conciliacion_catalinas(
        filas, lotes, cobros, cuotas_mv, tolerancia_pct=0.05
    )
    assert res_con_tol.imputadas_oracle == 1
    assert res_con_tol.sobrante_post_simulacion == 0
    assert filas_tol[0].categoria == "IMPUTADO_ORACLE"
    assert "-$0,26" in filas_tol[0].observacion

    # Sin tolerancia (0%) sigue exigiendo coincidencia exacta
    _, res_sin_tol, filas_sin, _ = simular_conciliacion_catalinas(
        filas, lotes, cobros, cuotas_mv, tolerancia_pct=0.0
    )
    assert res_sin_tol.imputadas_oracle == 0
    assert filas_sin[0].categoria == "FALTA_IMPUTAR"


def test_simulador_multimes_detecta_sobrante_tras_cubrir_deuda():
    """Al acumular 3 meses contra 2 cuotas impagas, el 3er mes pasa a SOBRANTE_SIMULACION."""
    cuotas_mv = [
        CuotaMvOracle("28690479", "ANA", 328747, "ACT LIQUIDADO", Decimal("2672.10"), 11, "202406", Decimal("2672.10")),
        CuotaMvOracle("28690479", "ANA", 328747, "ACT LIQUIDADO", Decimal("2672.10"), 12, "202407", Decimal("2672.10")),
    ]
    filas = [
        _fila("28690479", 2672.10, fecha="2026-08-31", fila_excel=1, archivo="AGO26.xlsx"),
        _fila("28690479", 2672.10, fecha="2026-09-30", fila_excel=1, archivo="SEP26.xlsx"),
        _fila("28690479", 2672.10, fecha="2026-10-31", fila_excel=1, archivo="OCT26.xlsx"),
    ]

    _, resumen, resultados, reconstruidos = simular_conciliacion_catalinas(
        filas, lotes_oracle=[], cobros_oracle=[], cuotas_mv=cuotas_mv
    )

    assert [r.categoria for r in resultados] == [
        "FALTA_IMPUTAR",
        "FALTA_IMPUTAR",
        "SOBRANTE_SIMULACION",
    ]
    assert resumen.saldo_mv_residual_dnis == 0.0
    assert resumen.importe_sobrante_post_simulacion == 2672.10
    assert reconstruidos[0].cuotas_impagas_residual == 0
    assert reconstruidos[0].importe_sobrante == 2672.10


def test_simulador_soporta_pago_agrupado_2x_y_excedente_parcial():
    """Una sola fila con 2 cuotas juntas (2x) o monto mayor al saldo se descompone sin perder centavos."""
    cuotas_mv = [
        CuotaMvOracle("30111222", "JUAN", 500001, "ACT LIQUIDADO", Decimal("1000.00"), 1, "202501", Decimal("1000.00")),
        CuotaMvOracle("30111222", "JUAN", 500001, "ACT LIQUIDADO", Decimal("1000.00"), 2, "202502", Decimal("500.00")),
    ]
    filas = [_fila("30111222", 2000.00, fecha="2026-08-31", fila_excel=1)]

    _, resumen, resultados, _ = simular_conciliacion_catalinas(
        filas, lotes_oracle=[], cobros_oracle=[], cuotas_mv=cuotas_mv
    )

    assert resultados[0].categoria == "FALTA_IMPUTAR"
    assert resultados[0].cuota_asignada_periodo == "2025-01 + 2025-02"
    assert resultados[0].importe_absorbido_deuda == 1500.00
    assert resultados[0].importe_sobrante == 500.00
    assert resumen.importe_falta_imputar_deuda == 1500.00
    assert resumen.importe_sobrante_post_simulacion == 500.00
    assert resumen.saldo_mv_residual_dnis == 0.0


def test_cartera_helpers_y_validaciones_de_contrato():
    assert clasificar_diagnostico_prestamo(0.0, 0.0) == "AL_DIA"
    assert clasificar_diagnostico_prestamo(5000.0, 2500.0) == "ERROR_IMPUTABLE"
    assert clasificar_diagnostico_prestamo(0.0, 4825.33) == "POSIBLE_SOBRANTE"
    assert clasificar_diagnostico_prestamo(5000.0, 0.0) == "MORA_SIN_ERRORES"

    assert clasificar_estado_cuota(2541.30, 0.0) == "SALDADA"
    assert clasificar_estado_cuota(2541.30, 906.30) == "PAGO_PARCIAL"
    assert clasificar_estado_cuota(2541.30, 2541.30) == "IMPAGA"

    prestamos_raw = [
        {"dni": "28690479", "idprestamo": 328748, "importe_cuota": 2541.30, "saldo_impago_mv": 5000.0},
    ]
    montos, cants = _asignar_errores_menos_uno(
        prestamos_raw,
        [("28690479", 2541.30), ("28690479", 9999.99)],
    )
    assert montos[328748] == 2541.30
    assert cants[328748] == 1

    with pytest.raises(ValidationError):
        CatalinasCarteraRequest(periodo_desde="202609", periodo_hasta="202605")
    with pytest.raises(ValidationError):
        CatalinasConciliacionRequest(filas=[])


def test_control_simple_04_clasifica_cobrado_no_cobrado_con_error_exacto_y_override():
    """Valida Reporte 04: 1 a 1 en duplicados, error literal de cobroerr (68 y -1) y override de periodo."""
    lotes = [
        LoteOracleInfo(idcobro=370958, periodo_haber="202608", fecha_recepcion="2026-09-30"),
    ]
    cobros = [
        CobroDetalleOracle(370958, 1, "28690479", 68, 328748, 2, Decimal("2541.30"), "202310", None),
        CobroDetalleOracle(370958, 2, "28690479", 68, 328748, 3, Decimal("2541.30"), "202310", "CUOTA INEXISTENTE"),
        CobroDetalleOracle(370958, 3, "34776005", -1, None, 3, Decimal("4825.33"), "202608", "PRESTAMO INEXISTENTE"),
    ]
    filas = [
        _fila("28690479", 2541.30, fecha="2026-08-31", fila_excel=2),
        _fila("28690479", 2541.30, fecha="2026-08-31", fila_excel=3),
        _fila("34776005", 4825.33, fecha="2026-08-31", fila_excel=8),
        _fila("99999999", 1000.00, fecha="2026-08-31", fila_excel=9),
    ]

    res = evaluar_control_simple_catalinas(filas, lotes, cobros)

    assert res.periodos_sin_lote == []
    assert res.resumen.cobrados == 1
    assert res.resumen.importe_cobrados == 2541.30
    assert res.resumen.no_cobrados == 3
    assert res.resumen.importe_no_cobrados == 8366.63
    assert round(res.resumen.importe_cobrados + res.resumen.importe_no_cobrados, 2) == res.resumen.total_importe_excel

    assert [f.estado for f in res.filas] == ["COBRADO", "NO_COBRADO", "NO_COBRADO", "NO_COBRADO"]
    assert res.filas[0].detalle_oracle == "APLICADO"
    assert res.filas[1].detalle_oracle == "Error 68: CUOTA INEXISTENTE"
    assert res.filas[2].detalle_oracle == "Error -1: PRESTAMO INEXISTENTE"
    assert res.filas[3].detalle_oracle == "No ingresado en el lote Oracle"

    # Con haber_estricto=True sin lote para 202601 avisa en periodos_sin_lote
    filas_ene = [_fila("28690479", 2541.30, fecha="2026-01-30", fila_excel=1)]
    res_sin_lote = evaluar_control_simple_catalinas(
        filas_ene, lotes, cobros, haber_estricto=True
    )
    assert res_sin_lote.haber_estricto is True
    assert res_sin_lote.periodos_sin_lote == ["202601"]
    assert res_sin_lote.filas[0].estado == "NO_COBRADO"
    assert "2026-01" in res_sin_lote.filas[0].detalle_oracle

    # Con haber_estricto=False (default) encuentra la imputacion posterior y advierte otro periodo
    lotes_ene_feb = [
        LoteOracleInfo(idcobro=369097, periodo_haber="202602", fecha_recepcion="2026-03-10"),
        LoteOracleInfo(idcobro=369500, periodo_haber="202603", fecha_recepcion="2026-04-10"),
    ]
    cobros_ene_feb = [
        CobroDetalleOracle(369097, 1, "28690479", 68, 328748, 2, Decimal("2541.30"), "202601", None),
        CobroDetalleOracle(369500, 1, "28690479", 68, 328748, 2, Decimal("2541.30"), "202602", None),
    ]
    res_flex = evaluar_control_simple_catalinas(
        filas_ene, lotes_ene_feb, cobros_ene_feb, haber_estricto=False
    )
    assert res_flex.haber_estricto is False
    assert res_flex.periodos_sin_lote == ["202601"]
    assert res_flex.periodos_posteriores_usados == ["202602"]
    assert res_flex.resumen.cobrados == 1
    assert res_flex.resumen.cobrados_mismo_periodo == 0
    assert res_flex.resumen.cobrados_otro_periodo == 1
    assert res_flex.filas[0].estado == "COBRADO"
    assert res_flex.filas[0].cobrado_en_otro_periodo is True
    assert res_flex.filas[0].idcobro == 369097
    assert res_flex.filas[0].periodo_haber_lote == "202602"
    assert res_flex.filas[0].fecha_recepcion_lote == "2026-03-10"
    assert "haber 2026-02" in res_flex.filas[0].detalle_oracle
    assert "Sin lote en 2026-01" in res_flex.filas[0].detalle_oracle

    # Con override 202608 + haber_estricto=True matchea normalmente en ese periodo
    res_override = evaluar_control_simple_catalinas(
        filas_ene, lotes, cobros, periodo_oracle_override="202608", haber_estricto=True
    )
    assert res_override.periodos_sin_lote == []
    assert res_override.filas[0].estado == "COBRADO"
    assert res_override.filas[0].cobrado_en_otro_periodo is False


def test_control_simple_04_margen_flexible_clasifica_aplicado_dentro_flexible_y_atencion():
    """Valida margen flexible en Reporte 04: APLICADO con centavos, No cobrado (Dentro del flexible) y (Atencion)."""
    lotes = [
        LoteOracleInfo(idcobro=369097, periodo_haber="202602", fecha_recepcion="2026-03-05"),
    ]
    cobros = [
        # Torres Enero 2026: aplicado por $2.746,72 (dif -$0,06 vs Excel $2.746,78)
        CobroDetalleOracle(369097, 14, "20003880", 68, 338551, 2, Decimal("2746.72"), "202601", None),
        # Perez: Error -1 $58.262,04 (cuota impaga cercana $58.626,04 = 0.62% -> DENTRO_FLEXIBLE)
        CobroDetalleOracle(369097, 20, "22145966", -1, None, 3, Decimal("58262.04"), "202602", "PRESTAMO INEXISTENTE"),
        # Gomez: Error -1 $10.000,00 (cuota impaga mas cercana $25.000,00 = 60% -> ATENCION)
        CobroDetalleOracle(369097, 21, "30111222", -1, None, 3, Decimal("10000.00"), "202602", "PRESTAMO INEXISTENTE"),
    ]
    cuotas = [
        CuotaMvOracle("22145966", "PEREZ MARIA", 337410, "ACT LIQUIDADO", Decimal("58626.04"), 2, "202502", Decimal("58626.04")),
        CuotaMvOracle("30111222", "GOMEZ JUAN", 340001, "ACT LIQUIDADO", Decimal("25000.00"), 1, "202601", Decimal("25000.00")),
        CuotaMvOracle("32399362", "MARTINEZ SILVIA", 339846, "ACT LIQUIDADO", Decimal("98981.14"), 1, "202602", Decimal("98981.14")),
    ]
    filas = [
        _fila("20003880", 2746.78, fecha="2026-01-30", fila_excel=90),
        _fila("22145966", 58262.04, fecha="2026-02-28", fila_excel=91),
        _fila("30111222", 10000.00, fecha="2026-02-28", fila_excel=92),
        _fila("32399362", 98981.14, fecha="2026-02-28", fila_excel=93),
    ]

    res = evaluar_control_simple_catalinas(
        filas,
        lotes,
        cobros,
        haber_estricto=False,
        usar_margen_flexible=True,
        tolerancia_pct=0.05,
        cuotas_oracle=cuotas,
    )

    assert res.usar_margen_flexible is True
    assert res.tolerancia_pct == 0.05
    assert res.resumen.cobrados == 1
    assert res.resumen.no_cobrados == 3
    assert res.resumen.no_cobrados_importe_exacto == 1
    assert res.resumen.no_cobrados_dentro_flexible == 1
    assert res.resumen.no_cobrados_atencion == 1

    f_torres, f_perez, f_gomez, f_martinez = res.filas
    assert f_torres.estado == "COBRADO"
    assert f_torres.cobrado_en_otro_periodo is True
    assert f_torres.idprestamo == 338551
    assert f_torres.importe_cercano == 2746.72
    assert "+$0,06" in f_torres.detalle_oracle

    assert f_perez.estado == "NO_COBRADO"
    assert f_perez.subestado_flexible == "DENTRO_FLEXIBLE"
    assert f_perez.idprestamo == 337410
    assert f_perez.importe_cercano == 58626.04
    assert "$58.262,04" in f_perez.detalle_oracle and "$58.626,04" in f_perez.detalle_oracle

    assert f_gomez.estado == "NO_COBRADO"
    assert f_gomez.subestado_flexible == "ATENCION"
    assert "por fuera del porcentaje flexible" in f_gomez.detalle_oracle

    assert f_martinez.estado == "NO_COBRADO"
    assert f_martinez.subestado_flexible == "IMPORTE_EXACTO"
    assert f_martinez.idprestamo == 339846


def test_control_simple_04_evita_lotes_desfasados_y_cuotas_futuras_sin_romper_mora():
    """Reglas 1-3: Febrero no toma #369097 (enero) ni #370052 (marzo); Junio si conserva #370620 (mora) y splits."""
    # Caso A: Febrero 2026 con #369097 (max_cuota=202601, sin lotes propios en 202601), #369504 (202602) y #370052 (202603)
    lotes_feb = [
        LoteOracleInfo(idcobro=369097, periodo_haber="202602", fecha_recepcion="2026-03-05"),
        LoteOracleInfo(idcobro=369504, periodo_haber="202602", fecha_recepcion="2026-03-31"),
        LoteOracleInfo(idcobro=370052, periodo_haber="202603", fecha_recepcion="2026-07-14"),
    ]
    cobros_feb = [
        CobroDetalleOracle(369097, 12, "20003880", 68, 338549, 2, Decimal("2746.72"), "202601", None),
        CobroDetalleOracle(369097, 14, "20003880", 68, 338551, 2, Decimal("2746.72"), "202601", None),
        CobroDetalleOracle(369504, 2906, "20003880", 68, 338549, 2, Decimal("2746.72"), "202602", None),
        CobroDetalleOracle(369504, 2808, "20003880", -1, None, 3, Decimal("2746.78"), "202602", "PRESTAMO INEXISTENTE"),
        CobroDetalleOracle(370052, 25, "20003880", 68, 338551, 2, Decimal("2746.72"), "202603", None),
    ]
    cuotas_torres = [
        CuotaMvOracle("20003880", "TORRES MYRIAM", 338551, "ACT PRE-LIQUIDADO", Decimal("2746.72"), 16, "202602", Decimal("2746.72")),
    ]
    filas_feb = [
        _fila("20003880", 2746.72, fecha="2026-02-27", fila_excel=88),
        _fila("20003880", 2746.78, fecha="2026-02-27", fila_excel=90),
    ]
    res_feb = evaluar_control_simple_catalinas(
        filas_feb,
        lotes_feb,
        cobros_feb,
        haber_estricto=False,
        usar_margen_flexible=True,
        tolerancia_pct=0.05,
        cuotas_oracle=cuotas_torres,
        periodos_con_lote_oracle={"202602", "202603"},
    )
    assert [l.idcobro for l in res_feb.lotes_detectados] == [369504]
    assert res_feb.filas[0].estado == "COBRADO"
    assert res_feb.filas[0].idcobro == 369504
    assert res_feb.filas[0].cuota_periodo == "2026-02"
    # Fila #90 no debe robar #369097 (2026-01) ni #370052 (2026-03) -> No cobrado (Dentro del flexible)
    assert res_feb.filas[1].estado == "NO_COBRADO"
    assert res_feb.filas[1].subestado_flexible == "DENTRO_FLEXIBLE"
    assert res_feb.filas[1].idprestamo == 338551
    assert res_feb.filas[1].cuota_periodo == "2026-02"

    # Caso B: Junio 2026 conserva #370620 (mora 202605, porque 202605 SI tiene lotes) y rechaza #370725 (cuota futura 2026-07)
    lotes_jun = [
        LoteOracleInfo(idcobro=370620, periodo_haber="202606", fecha_recepcion="2026-07-31"),
        LoteOracleInfo(idcobro=370725, periodo_haber="202607", fecha_recepcion="2026-08-31"),
    ]
    cobros_jun = [
        CobroDetalleOracle(370620, 1, "11111111", 68, 330001, 2, Decimal("5000.00"), "202605", None),
        CobroDetalleOracle(370725, 2, "22222222", 68, 330002, 2, Decimal("8000.00"), "202607", None),
    ]
    filas_jun = [
        _fila("11111111", 5000.00, fecha="2026-06-30", fila_excel=1),
        _fila("22222222", 8000.00, fecha="2026-06-30", fila_excel=2),
    ]
    res_jun = evaluar_control_simple_catalinas(
        filas_jun,
        lotes_jun,
        cobros_jun,
        haber_estricto=False,
        periodos_con_lote_oracle={"202605", "202606", "202607"},
    )
    assert res_jun.filas[0].estado == "COBRADO"
    assert res_jun.filas[0].idcobro == 370620
    assert res_jun.filas[1].estado == "NO_COBRADO"

    # Caso C: Split Murgia (2025-09 + 2025-10 en haber 2025-10) sigue entrando para Sep 2025 porque MIN(cuota)=2025-09 <= 2025-09
    lotes_sep = [
        LoteOracleInfo(idcobro=368041, periodo_haber="202509", fecha_recepcion="2025-10-07"),
        LoteOracleInfo(idcobro=368191, periodo_haber="202510", fecha_recepcion="2025-11-07"),
    ]
    cobros_sep = [
        CobroDetalleOracle(368191, 1, "20397430", 68, 339921, 2, Decimal("50000.00"), "202509", None),
        CobroDetalleOracle(368191, 2, "20397430", 68, 339921, 2, Decimal("48981.40"), "202510", None),
    ]
    res_sep = evaluar_control_simple_catalinas(
        [_fila("20397430", 98981.40, fecha="2025-09-30", fila_excel=111)],
        lotes_sep,
        cobros_sep,
        haber_estricto=False,
        periodos_con_lote_oracle={"202509", "202510"},
    )
    assert res_sep.filas[0].estado == "COBRADO"
    assert res_sep.filas[0].cobrado_en_otro_periodo is True
    assert res_sep.filas[0].cuota_periodo == "2025-09 + 2025-10"

    # Caso D: En el mismo periodo_haber (202510), prioriza cuota 2025-10 sobre 2025-09 cuando ambas existen en #368191
    cobros_oct = [
        CobroDetalleOracle(368191, 1, "20003880", 68, 338551, 2, Decimal("2746.72"), "202509", None),
        CobroDetalleOracle(368191, 2, "20003880", 68, 338551, 2, Decimal("2746.72"), "202510", None),
    ]
    res_oct = evaluar_control_simple_catalinas(
        [_fila("20003880", 2746.72, fecha="2025-10-31", fila_excel=180)],
        [LoteOracleInfo(idcobro=368191, periodo_haber="202510", fecha_recepcion="2025-11-07")],
        cobros_oct,
        mapa_cuotas_oracle={(338551, "202509"): (11, 18), (338551, "202510"): (12, 18)},
    )
    assert res_oct.filas[0].estado == "COBRADO"
    assert res_oct.filas[0].cuota_periodo == "2025-10"
    assert res_oct.filas[0].numero_cuota == "12 / 18"

    # Caso E: Mora vieja (2025-04) en lote masivo 5 meses despues (2026-09) NO tapa un Error 68 de 2026-04
    lotes_mora = [
        LoteOracleInfo(idcobro=370057, periodo_haber="202604", fecha_recepcion="2026-07-15"),
        LoteOracleInfo(idcobro=371139, periodo_haber="202609", fecha_recepcion="2026-10-29"),
    ]
    cobros_mora = [
        CobroDetalleOracle(370057, 1, "23253148", 68, 339081, 3, Decimal("42341.19"), "202604", "CUOTA INEXISTENTE"),
        CobroDetalleOracle(371139, 1, "23253148", 68, 339081, 2, Decimal("42341.19"), "202504", None),
    ]
    res_mora = evaluar_control_simple_catalinas(
        [_fila("23253148", 42341.19, fecha="2026-04-30", fila_excel=19)],
        lotes_mora,
        cobros_mora,
        haber_estricto=False,
        cant_registros_por_lote={370057: 3297, 371139: 2880},
    )
    assert res_mora.filas[0].estado == "NO_COBRADO"
    assert "CUOTA INEXISTENTE" in res_mora.filas[0].detalle_oracle

    # Caso F: CSV de imputacion asigna cuota impaga mas vieja (FIFO) sin repetir haber en duplicados
    cuotas_fifo = [
        CuotaMvOracle("20003880", "TORRES", 338551, "ACT PRE-LIQUIDADO", Decimal("2746.72"), 14, "202512", Decimal("2746.72")),
        CuotaMvOracle("20003880", "TORRES", 338551, "ACT PRE-LIQUIDADO", Decimal("2746.72"), 16, "202602", Decimal("2746.72")),
    ]
    filas_dup = [
        _fila("20003880", 2746.78, fecha="2026-04-30", fila_excel=1),
        _fila("20003880", 2746.78, fecha="2026-04-30", fila_excel=2),
        _fila("20003880", 2746.78, fecha="2026-04-30", fila_excel=3),
    ]
    res_csv = evaluar_control_simple_catalinas(
        filas_dup,
        lotes_oracle=[],
        cobros_oracle=[],
        haber_estricto=True,
        usar_margen_flexible=True,
        tolerancia_pct=0.05,
        cuotas_oracle=cuotas_fifo,
    )
    assert res_csv.filas[0].subestado_flexible == "DENTRO_FLEXIBLE"
    assert res_csv.filas[0].haber_imputacion_csv == "202512"
    assert res_csv.filas[0].importe_imputacion_csv == 2746.72
    assert res_csv.filas[1].subestado_flexible == "DENTRO_FLEXIBLE"
    assert res_csv.filas[1].haber_imputacion_csv == "202602"
    assert res_csv.filas[1].importe_imputacion_csv == 2746.72
    # Tercera fila ya no tiene cuotas impagas libres -> pasa a ATENCION para mantener paridad 1 a 1 con el CSV
    assert res_csv.filas[2].subestado_flexible == "ATENCION"
    assert res_csv.filas[2].haber_imputacion_csv is None
    assert res_csv.filas[2].importe_imputacion_csv is None
    assert "cubiertas por filas previas" in res_csv.filas[2].detalle_oracle

    # Caso H: Cuota con pago parcial previo (saldo pendiente distinto de cuota completa) pasa a ATENCION con motivo
    cuotas_parcial = [
        CuotaMvOracle("17748418", "DZIEMID", 337062, "ACT LIQUIDADO", Decimal("65327.55"), 18, "202601", Decimal("58795.00")),
    ]
    res_parcial = evaluar_control_simple_catalinas(
        [_fila("17748418", 65327.55, fecha="2026-01-30", fila_excel=27)],
        lotes_oracle=[],
        cobros_oracle=[],
        haber_estricto=True,
        usar_margen_flexible=True,
        tolerancia_pct=0.05,
        cuotas_oracle=cuotas_parcial,
    )
    assert res_parcial.filas[0].subestado_flexible == "ATENCION"
    assert res_parcial.filas[0].haber_imputacion_csv is None
    assert "pago parcial previo" in res_parcial.filas[0].detalle_oracle
    assert "$58.795,00" in res_parcial.filas[0].detalle_oracle

    # Caso G: Error 68 en prestamo mellizo sin cuotas impagas (#338870) usa prestamo sugerido con cuota impaga (#338871)
    lotes_castillo = [LoteOracleInfo(idcobro=368901, periodo_haber="202512", fecha_recepcion="2026-02-05")]
    cobros_castillo = [
        CobroDetalleOracle(368901, 1, "18107776", 68, 338870, 3, Decimal("43304.25"), "202512", "CUOTA INEXISTENTE"),
    ]
    cuotas_castillo = [
        CuotaMvOracle("18107776", "CASTILLO", 338870, "SALDADO", Decimal("43304.25"), 12, "202512", Decimal("0.00")),
        CuotaMvOracle("18107776", "CASTILLO", 338871, "ACT LIQUIDADO", Decimal("43304.25"), 11, "202511", Decimal("43304.25")),
    ]
    res_castillo = evaluar_control_simple_catalinas(
        [_fila("18107776", 43304.25, fecha="2025-12-30", fila_excel=28)],
        lotes_castillo,
        cobros_castillo,
        haber_estricto=True,
        usar_margen_flexible=True,
        tolerancia_pct=0.05,
        cuotas_oracle=cuotas_castillo,
    )
    assert res_castillo.filas[0].subestado_flexible == "IMPORTE_EXACTO"
    assert res_castillo.filas[0].idprestamo == 338871
    assert res_castillo.filas[0].haber_imputacion_csv == "202511"
    assert res_castillo.filas[0].importe_imputacion_csv == 43304.25


def test_auditoria_lotes_05_detecta_mes_faltante_desfase_demora_y_cancelacion():
    """Valida Reporte 05: clasificacion de lotes, mes 202601 faltante y alertas operativas."""
    filas_raw = [
        # Lote masivo en 202512 con demora > 45 dias y unico lote con errores 68
        {
            "idcobro": 368500,
            "periodo_haber": "202512",
            "fecha_recepcion": "2026-03-01",
            "idtipocobro": 1,
            "tipo_cobro": "COBRO ENTE",
            "cant_registros_lote": 3400,
            "filas_aplicadas_68": 120,
            "importe_aplicado_68": 1500000.0,
            "filas_error_68": 14,
            "importe_error_68": 210000.0,
            "filas_sin_aplicar_68": 0,
            "importe_sin_aplicar_68": 0.0,
            "cuota_min_periodo": "202401",
            "cuota_max_periodo": "202512",
        },
        # 202601 faltante; en 202602 se cargan dos lotes cuyas cuotas llegan solo hasta 202601
        {
            "idcobro": 369097,
            "periodo_haber": "202602",
            "fecha_recepcion": "2026-03-10",
            "idtipocobro": 1,
            "tipo_cobro": "COBRO ENTE",
            "cant_registros_lote": 3200,
            "filas_aplicadas_68": 110,
            "importe_aplicado_68": 1400000.0,
            "filas_error_68": 5,
            "importe_error_68": 50000.0,
            "filas_sin_aplicar_68": 0,
            "importe_sin_aplicar_68": 0.0,
            "cuota_min_periodo": "202405",
            "cuota_max_periodo": "202601",
        },
        {
            "idcobro": 369104,
            "periodo_haber": "202602",
            "fecha_recepcion": "2026-03-12",
            "idtipocobro": 1,
            "tipo_cobro": "COBRO ENTE",
            "cant_registros_lote": 42,
            "filas_aplicadas_68": 3,
            "importe_aplicado_68": 35000.0,
            "filas_error_68": 0,
            "importe_error_68": 0.0,
            "filas_sin_aplicar_68": 0,
            "importe_sin_aplicar_68": 0.0,
            "cuota_min_periodo": "202509",
            "cuota_max_periodo": "202601",
        },
        # Cancelacion anticipada sin periodo_haber
        {
            "idcobro": 369200,
            "periodo_haber": None,
            "fecha_recepcion": "2026-03-15",
            "idtipocobro": 7,
            "tipo_cobro": "COBRO CANCELACION CUOTAS",
            "cant_registros_lote": 3,
            "filas_aplicadas_68": 3,
            "importe_aplicado_68": 95000.0,
            "filas_error_68": 0,
            "importe_error_68": 0.0,
            "filas_sin_aplicar_68": 0,
            "importe_sin_aplicar_68": 0.0,
            "cuota_min_periodo": "202603",
            "cuota_max_periodo": "202605",
        },
    ]

    req = CatalinasLotesRequest(periodo_desde="202512", periodo_hasta="202602")
    res = construir_auditoria_lotes(filas_raw, req)

    assert res.meses_sin_lote == ["202601"]
    assert res.resumen.total_lotes == 4
    assert res.resumen.lotes_masivos == 2
    assert res.resumen.lotes_secundarios == 1
    assert res.resumen.lotes_cancelacion == 1
    assert res.resumen.meses_sin_lote_count == 1
    assert res.resumen.lotes_con_alertas == 4
    assert res.resumen.importe_aplicado_total == 3030000.0
    assert res.resumen.importe_errores_68_total == 260000.0

    by_id = {l.idcobro: l for l in res.lotes}
    assert by_id[368500].clasificacion == "MASIVO"
    assert any("demora" in a for a in by_id[368500].alertas)
    assert any("Único lote del mes" in a for a in by_id[368500].alertas)

    assert by_id[369097].clasificacion == "MASIVO"
    assert any("2026-01" in a and "anterior al período 2026-02" in a for a in by_id[369097].alertas)
    # En 202602 hay 2 lotes COBRO ENTE -> no debe alertar "Unico lote del mes"
    assert not any("Único lote del mes" in a for a in by_id[369097].alertas)

    assert by_id[369104].clasificacion == "SECUNDARIO"
    assert by_id[369200].clasificacion == "CANCELACION"
    assert any("cancelación anticipada" in a for a in by_id[369200].alertas)

    with pytest.raises(ValidationError):
        CatalinasLotesRequest(periodo_desde="202605", periodo_hasta="202601")


