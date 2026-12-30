"""Reporte 09: cuenta corriente de Huarpes. Datos inventados; no usa Oracle."""

from datetime import datetime
from decimal import Decimal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.features.reportes_extra import catalinas_rendiciones as rendiciones
from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CobroDetalleOracle,
    CuotaMvOracle,
    LoteOracleInfo,
)
from app.features.reportes_extra.catalinas_control_multiple_service import DatosOracle
from app.features.reportes_extra.catalinas_cuenta_corriente import (
    Cuota,
    Fijas,
    Fila,
    Pago,
    armar_cuenta,
    cuotas_pagadas_de_mas,
)
from app.features.reportes_extra.catalinas_cuenta_corriente_service import (
    CuentaCorrienteService,
    armar_cuentas,
)
from app.features.reportes_extra.catalinas_imputaciones_model import CatalinasImputacion
from app.features.reportes_extra.catalinas_rendiciones import ExcelAGuardar, GuardarRendicionesRequest
from app.features.reportes_extra.catalinas_rendiciones_model import (
    CatalinasRendicion,
    CatalinasRendicionFila,
)
from main import app


def F(n, mes, pesos):
    return Fila(n, f"{mes[:4]}-{mes[4:]}-28", round(pesos * 100))


def P(lote, cuota, pesos, haber, reg=1, recibido=None, masivo=False, prestamo=1):
    return Pago(
        lote, reg, prestamo, cuota, round(pesos * 100), haber,
        recibido or f"{haber[:4]}-{haber[4:]}-30", masivo,
    )


def Q(haber, pesos, saldo=None, prestamo=1):
    return Cuota(prestamo, haber, round(pesos * 100), round((pesos if saldo is None else saldo) * 100))


def armar(filas, pagos=(), cuotas=(), excel=None, fijas=None):
    return armar_cuenta(
        filas, pagos, cuotas, meses_con_excel=excel or {f.mes for f in filas}, fijas=fijas
    )


def destinos(cuenta):
    return {f.numero: [c[1] for c, _ in p.cuotas] for p in cuenta.propuestas for f in p.filas}


def test_las_piezas_se_acomodan_al_cargar_otro_excel():
    cuotas = [Q(m, 1000) for m in ("202609", "202610", "202611", "202612")]
    diciembre = [F(n, "202612", 1000) for n in (1, 2, 3)]
    assert destinos(armar(diciembre, cuotas=cuotas)) == {1: ["202609"], 2: ["202610"], 3: ["202611"]}
    con_octubre = armar([F(9, "202610", 1000), *diciembre], cuotas=cuotas)
    assert destinos(con_octubre) == {9: ["202609"], 1: ["202610"], 2: ["202611"], 3: ["202612"]}
    assert con_octubre.estado == "POR_IMPUTAR"


def test_lo_imputado_no_se_mueve_y_lo_nuevo_toma_otra_cuota():
    cuotas = [Q("202609", 1000), Q("202610", 1000, 0)]
    cuenta = armar(
        [F(1, "202612", 1000), F(9, "202610", 1000)], [P(5, "202610", 1000, "202612")], cuotas
    )
    assert [(v.filas[0].numero, v.pagos[0].haber_cuota) for v in cuenta.vinculos] == [(1, "202610")]
    assert destinos(cuenta) == {9: ["202609"]}


def test_el_resto_que_llega_despues_completa_la_cuota():
    corta, resto = F(1, "202605", 24500), F(2, "202607", 500)
    pago = P(5, "202605", 25000, "202605")
    sola = armar([corta], [pago], [Q("202605", 25000, 0)])
    assert (sola.estado, sola.vinculos[0].falta) == ("CON_DIFERENCIA", 50000)
    completa = armar([corta, resto], [pago], [Q("202605", 25000, 0), Q("202606", 25000)])
    assert (completa.estado, completa.propuestas) == ("CIERRA", [])
    # Tambien si el historial ya habia fijado la primera parte.
    fija = armar([corta, resto], [pago], [Q("202606", 25000)], fijas=Fijas(pagadas=[(corta, pago)]))
    assert (fija.estado, len(fija.vinculos[0].filas)) == ("CIERRA", 2)


def test_dos_partes_sin_imputar_se_juntan_antes_que_usar_el_margen():
    cuenta = armar(
        [F(1, "202605", 24500), F(2, "202607", 500)], cuotas=[Q("202605", 25000), Q("202606", 25000)]
    )
    assert [(p.tipo, len(p.filas)) for p in cuenta.propuestas] == [("PARTES", 2)]


def test_una_parte_sola_no_da_por_cubierta_la_cuota():
    cuenta = armar([F(1, "202605", 400), F(2, "202606", 300)], cuotas=[Q("202605", 1000)])
    assert [(p.tipo, p.cuotas[0][1]) for p in cuenta.propuestas] == [("PARCIAL", 40000), ("PARCIAL", 30000)]


def test_una_fila_pagada_en_dos_lotes():
    pagos = [P(5, "202604", 300, "202605"), P(6, "202604", 700, "202606")]
    cuenta = armar([F(1, "202605", 1000)], pagos, [Q("202604", 1000, 0)], excel={"202605", "202606"})
    assert (cuenta.estado, len(cuenta.vinculos[0].pagos)) == ("CIERRA", 2)


def test_el_cobro_de_un_mes_sin_excel_no_tapa_una_fila_vieja():
    """El peor caso: dar por imputada una fila con el pago de un Excel que no se cargo."""
    fila = F(1, "202605", 1000)
    mensual = P(5, "202607", 1000, "202607", masivo=True)
    cuotas = [Q("202605", 1000)]
    cuenta = armar([fila], [mensual], cuotas)
    assert destinos(cuenta) == {1: ["202605"]}
    assert (cuenta.pagos_esperan_excel, cuenta.aplicado) == ([mensual], 0)
    al_cargar = armar([fila, F(2, "202607", 1000)], [mensual], cuotas)
    assert al_cargar.vinculos[0].filas[0].numero == 2
    assert destinos(al_cargar) == {1: ["202605"]}


def test_sobra_un_pago_o_sobra_una_fila():
    pagos = [P(5, "202604", 1000, "202605"), P(6, "202605", 1000, "202605")]
    de_mas = armar([F(1, "202605", 1000)], pagos)
    assert (de_mas.estado, [p.idcobro for p in de_mas.pagos_sin_fila]) == ("APLICADO_SIN_FILA", [6])
    sin_cuota = armar([F(1, "202605", 1000), F(2, "202605", 1000)], pagos[:1], [Q("202604", 1000, 0)])
    assert (sin_cuota.estado, len(sin_cuota.filas_sin_cuota)) == ("RENDIDO_SIN_CUOTA", 1)


def test_un_pago_anterior_a_la_fila_evita_proponerla_pero_se_confirma():
    fila = F(1, "202608", 1000)
    pago = P(5, "202503", 1000, "202606")
    cuenta = armar([fila], [pago], [Q("202504", 1000)], excel={"202606", "202608"})
    assert (cuenta.estado, cuenta.propuestas) == ("A_CONFIRMAR", [])
    descartado = armar(
        [fila], [pago], [Q("202504", 1000)], excel={"202606", "202608"},
        fijas=Fijas(descartados={1: {pago.clave}}),
    )
    assert (descartado.estado, destinos(descartado)) == ("REVISAR", {1: ["202504"]})


def test_un_digito_de_menos_deja_el_resto_por_aplicar():
    cuota = Q("202601", 65327.55, 58795)
    pago = P(5, "202601", 6532.55, "202602")
    cuenta = armar([F(1, "202601", 65327.55)], [pago], [cuota])
    assert (cuenta.vinculos[0].certeza, cuenta.estado) == ("TIPEO", "POR_IMPUTAR")
    assert [(p.tipo, p.cuotas) for p in cuenta.propuestas] == [("RESTO", [((1, "202601"), 5879500)])]
    # Si se aplico la cuota justa no hay error de carga aunque se parezca.
    justa = armar(
        [F(1, "202605", 11673.95)], [P(5, "202605", 14673.95, "202605")], [Q("202605", 14673.95, 0)]
    )
    assert justa.vinculos == []


def test_una_fila_que_junta_un_pago_y_una_cuota_impaga():
    cuenta = armar(
        [F(1, "202505", 34990.48)], [P(5, "202407", 8018.12, "202505")],
        [Q("202407", 26972.36, 0), Q("202408", 26972.36)],
    )
    assert (cuenta.estado, len(cuenta.vinculos)) == ("POR_IMPUTAR", 1)
    assert [(p.tipo, p.cuotas) for p in cuenta.propuestas] == [("RESTO", [((1, "202408"), 2697236)])]


def test_cuota_pagada_de_mas():
    cuotas = [Q("202601", 1000, 0), Q("202602", 1000, 0)]
    pagos = [P(5, "202601", 1000, "202601"), P(6, "202601", 30, "202602"), P(7, "202602", 1000, "202602")]
    assert cuotas_pagadas_de_mas(cuotas, pagos) == {(1, "202601"): 3000}


# --- Servicio ---------------------------------------------------------------------------------------


def _rendida(archivo, n, importe, fecha, dni="20000001"):
    return rendiciones.FilaRendida(archivo, n, fecha, dni, "PERSONA PRUEBA", importe)


def _datos(pagos, cuotas, lotes, registros=None):
    return DatosOracle(
        lotes=[LoteOracleInfo(*x) for x in lotes],
        cobros=[
            CobroDetalleOracle(lote, reg, "20000001", 68, 1, 2, Decimal(imp), cuota, None)
            for lote, reg, cuota, imp in pagos
        ],
        cuotas=[
            CuotaMvOracle("20000001", "PERSONA PRUEBA", 1, "ACT", Decimal(imp), n, haber, Decimal(saldo))
            for n, (haber, imp, saldo) in enumerate(cuotas, 1)
        ],
        registros_por_lote=registros or {},
    )


def _registro(fila, cuota, origen="CSV", pago=(None, None)):
    return CatalinasImputacion(
        id=1, operacion="op", origen=origen, vigente=True, archivo=fila.archivo, fila_excel=fila.fila_excel,
        fecha=fila.fecha, dni=fila.dni, importe_centavos=round(fila.importe * 100), idprestamo=1,
        haber_cuota=cuota, importe_imputado_centavos=round(fila.importe * 100), idcobro=pago[0],
        idcobroreg=pago[1], usuario="operadora", creado_en=datetime(2026, 12, 30, 12),
    )


def test_el_servicio_explica_cada_fila_y_cada_pago():
    filas = [_rendida("mayo.xlsx", 1, 1000, "2026-05-30"), _rendida("mayo.xlsx", 2, 1000, "2026-05-30")]
    datos = _datos(
        [(9, 1, "202604", "1000"), (10, 1, "202607", "1000")],
        [("202604", "1000", "0"), ("202605", "1000", "1000"), ("202607", "1000", "0")],
        [(9, "202605", "2026-06-10"), (10, "202607", "2026-08-10")], {9: 30, 10: 3000},
    )
    res = armar_cuentas(filas, datos, [])
    (p,) = res.personas
    assert (p.estado, p.rendido, p.aplicado, p.espera_excel, p.propuesto) == ("POR_IMPUTAR", 2000, 1000, 1000, 1000)
    assert [f.situacion for f in p.filas] == ["PAGADA", "PROPUESTA"]
    assert "cuota 2026-05 del préstamo #1" in p.filas[1].detalle
    assert {c.haber_cuota: [x.situacion for x in c.pagos] for c in p.cuotas} == {
        "202604": ["CON_FILA"], "202605": [], "202607": ["ESPERA_EXCEL"],
    }
    assert res.meses_sin_excel == ["2026-06", "2026-07"]
    assert [(m.mes, m.sin_excel) for m in p.meses] == [("2026-05", False), ("2026-07", True)]


def test_el_historial_fija_piezas_y_reserva_lo_que_salio_en_csv():
    filas = [_rendida("mayo.xlsx", n, 1000, "2026-05-30") for n in (1, 2)]
    cuotas = [("202604", "1000", "0"), ("202605", "1000", "1000"), ("202606", "1000", "1000")]
    datos = _datos([(9, 1, "202604", "1000")], cuotas, [(9, "202605", "2026-06-10")])
    confirmada = _registro(filas[1], "202604", "CONFIRMADA", (9, 1))
    (p,) = armar_cuentas(filas, datos, [confirmada, _registro(filas[0], "202605")]).personas
    assert [(f.situacion, f.certeza) for f in p.filas] == [("EN_CSV", None), ("PAGADA", "HISTORIAL")]
    # Una fila de un Excel que ya no esta cargado se guarda su pago y su cuota.
    ajenas = [_rendida("junio.xlsx", n, 1000, "2026-06-30") for n in (1, 2)]
    registros = [_registro(ajenas[0], "202604", "CONFIRMADA", (9, 1)), _registro(ajenas[1], "202605")]
    (p,) = armar_cuentas(filas[:1], datos, registros).personas
    assert "2026-06" in p.filas[0].detalle and p.espera_excel == 1000


# --- Excel guardados --------------------------------------------------------------------------------


@pytest.fixture
def db():
    motor = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(motor, tables=[CatalinasRendicion.__table__, CatalinasRendicionFila.__table__])
    with sessionmaker(bind=motor)() as sesion:
        yield sesion
    motor.dispose()


def _excel(archivo, *importes, fecha="2026-05-31", **extra):
    filas = [
        {"archivo": archivo, "fila_excel": n, "dni": "20000001", "nombre": "PERSONA", "importe": i, "fecha": fecha}
        for n, i in enumerate(importes, 1)
    ]
    return GuardarRendicionesRequest(archivos=[ExcelAGuardar(archivo=archivo, filas=filas, **extra)])


def test_un_excel_corregido_reemplaza_y_no_se_suma_dos_veces(db):
    def cargar(*args, **kw):
        return rendiciones.guardar(db, _excel(*args, **kw), "operadora")[0].resultado

    assert cargar("mayo.xlsx", 100, 200.1) == "GUARDADO"
    assert cargar("mayo renombrado.xlsx", 200.1, 100) == "REPETIDO"
    assert cargar("mayo CORRECTO.xlsx", 100, 250) == "A_DEFINIR"
    assert [r.archivo for r in rendiciones.listar(db)] == ["mayo.xlsx"]
    assert cargar("mayo CORRECTO.xlsx", 100, 250, si_existe="REEMPLAZAR") == "GUARDADO"
    assert [f.importe for f in rendiciones.filas_vigentes(db)] == [100, 250]
    assert cargar("mayo parte 2.xlsx", 75, si_existe="SUMAR") == "GUARDADO"
    assert [(r.archivo, r.importe) for r in rendiciones.listar(db)] == [
        ("mayo CORRECTO.xlsx", 350), ("mayo parte 2.xlsx", 75),
    ]
    assert db.query(CatalinasRendicion).count() == 3  # el reemplazado queda como constancia


def test_quitar_un_excel(db):
    rendiciones.guardar(db, _excel("mayo.xlsx", 100), "operadora")
    (r,) = rendiciones.listar(db)
    rendiciones.quitar(db, r.id, "supervisora")
    assert rendiciones.filas_vigentes(db) == []
    with pytest.raises(HTTPException):
        rendiciones.quitar(db, r.id, "supervisora")
    assert rendiciones.guardar(db, _excel("mayo.xlsx", 100), "operadora")[0].resultado == "GUARDADO"


def test_las_consultas_son_validas_en_sql_server():
    consultas = []

    class SesionFalsa:
        def _guardar(self, consulta):
            consultas.append(str(consulta.compile(dialect=mssql.dialect())))
            return []

        scalars = execute = _guardar

    rendiciones.listar(SesionFalsa())
    rendiciones.filas_vigentes(SesionFalsa())
    assert len(consultas) == 2 and all(" IS 1" not in c and "vigente = 1" in c for c in consultas)


def test_sin_excel_no_consulta_oracle_y_pide_sesion():
    def no_llamar(*_):
        raise AssertionError("no tenía que consultar")

    assert CuentaCorrienteService(lambda: [], no_llamar, no_llamar).calcular().personas == []
    ruta = "/api/v1/reportes-extra/catalinas-cuenta-corriente"
    with_cliente = TestClient(app)
    assert with_cliente.get(ruta).status_code == 401
    assert with_cliente.get(f"{ruta}/rendiciones").status_code == 401
    assert with_cliente.post(f"{ruta}/rendiciones", json={"archivos": []}).status_code in (401, 422)
    assert with_cliente.post(f"{ruta}/rendiciones/1/quitar").status_code == 401
