"""Reporte de cuotas de CoopYa por haber. Todos los datos son ficticios."""

from contextlib import contextmanager
from datetime import date, datetime
from decimal import Decimal
import io
import zipfile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pyodbc
import pytest

from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.cuotas_coopya import controller, service as servicio
from app.features.cuotas_coopya.service import Cuota, Movimiento, armar_fila

FILTROS = {"servicios": ["CUOTA_SOCIAL"], "bancos": ["ICBC"], "haber_desde": "2026-11", "haber_hasta": "2026-11",
           "estados": ["COBRADO", "PARCIAL", "RECHAZADO", "REVERTIDO", "ESPERANDO"]}
URL = "/reportes/monolito/cuotas"


def cuota(estado="EN_PROCESO", importe=550_000, haber="2026-11"):
    return Cuota(1, 501, "Prueba", "Ana", "11111111", haber, estado, importe)


def mov(id_=10, resultado="", importe=550_000, banco="ICBC", dia=11, tipo="", origen=None, motivo="", lista=900):
    return Movimiento(id_, banco, resultado, tipo, origen, motivo, importe, date(2026, 11, dia),
                      lista if banco == "ICBC" else None, f"CBU{id_}" if banco == "ICBC" else "")


def fila(c, *movimientos, cbu=""):
    return armar_fila(c, list(movimientos), ["ICBC"], cbu)


def test_un_cobro_muestra_su_lista_y_su_cbu():
    f = fila(cuota("PAGADA"), mov(10, "R10", dia=2, lista=900), mov(11, "OK", dia=11, lista=901))
    assert (f.estado, f.cobrado_centavos, f.lista, f.cbu, f.motivo) == ("COBRADO", 550_000, 901, "CBU11", "")
    assert (f.envios, f.sin_responder, f.vencimiento) == (2, 0, date(2026, 11, 11))


def test_un_rechazo_se_ve_aunque_haya_otro_envio_sin_responder():
    f = fila(cuota(), mov(10, "R10"), mov(11, "", dia=20))
    assert (f.estado, f.motivo, f.cobrado_centavos) == ("RECHAZADO", "R10 · Falta de fondos", 0)
    assert (f.lista, f.envios, f.sin_responder) == (900, 2, 1)


@pytest.mark.parametrize("haber, importe, cobrado, estado, mostrado", [
    ("2026-10", 725_000, 550_000, "COBRADO", 550_000),
    ("2026-11", 725_000, 550_000, "COBRADO", 550_000), ("2026-12", 725_000, 550_000, "COBRADO", 550_000),
    ("2027-01", 725_000, 550_000, "PARCIAL", 725_000), ("2026-11", 725_000, 300_000, "PARCIAL", 725_000),
    ("2026-11", 725_000, 725_000, "COBRADO", 725_000),
])
def test_un_parcial_de_5500_por_el_cambio_de_valor_cuenta_como_cobrado(haber, importe, cobrado, estado, mostrado):
    f = fila(cuota("PAGADA" if cobrado >= importe else "PARCIAL", importe, haber), mov(10, "OK", cobrado))
    assert (f.estado, f.importe_centavos, f.cobrado_centavos) == (estado, mostrado, cobrado)


def test_lo_no_cobrado_muestra_el_importe_que_se_presento():
    assert fila(cuota(importe=725_000), mov()).importe_centavos == 550_000
    assert fila(cuota(importe=725_000), mov(resultado="R10", importe=725_000)).importe_centavos == 725_000


def test_un_cobro_revertido_no_figura_como_cobrado():
    ajuste = mov(12, "OK", banco="MANUAL", tipo="AJUSTE_POSITIVO", origen=10)
    f = fila(cuota("PENDIENTE"), mov(10, "OK"), ajuste)
    assert (f.estado, f.cobrado_centavos, f.lista) == ("REVERTIDO", 0, 900)
    # Si después se cobró de nuevo, cuenta ese cobro.
    f = fila(cuota("PAGADA"), mov(10, "OK"), ajuste, mov(13, "OK", lista=905))
    assert (f.estado, f.cobrado_centavos, f.lista) == ("COBRADO", 550_000, 905)


def test_sin_presentar_usa_el_cbu_registrado_y_la_inactiva_se_distingue():
    f = fila(cuota("PENDIENTE"), cbu="CBU-REGISTRADO")
    assert (f.estado, f.cbu, f.lista, f.envios) == ("SIN_PRESENTAR", "CBU-REGISTRADO", None, 0)
    assert fila(cuota("INACTIVA")).estado == "INACTIVA"


def test_deja_afuera_lo_que_solo_paso_por_otro_banco():
    assert fila(cuota(), mov(banco="BAPRO")) is None
    assert fila(cuota("PAGADA"), mov(banco="BAPRO"), mov(11, "OK", banco="MANUAL", motivo="[origen: Efectivo]")) is None


def test_un_cobro_manual_de_un_debito_icbc_cuenta_como_cobrado():
    manual = mov(11, "OK", banco="MANUAL", tipo="PAGO_MANUAL", motivo="Débito [origen: DEBITO ICBC]", dia=1)
    f = fila(cuota("PAGADA"), mov(10, "NP"), manual)
    assert (f.estado, f.motivo, f.cbu, f.envios) == ("COBRADO", "Cobro manual", "CBU10", 1)
    assert fila(cuota("PAGADA"), manual).estado == "COBRADO"


class CursorFalso:
    def __init__(self):
        self.pedidos, self.filas = [], []

    def execute(self, sql, *parametros):
        self.pedidos.append((sql, parametros))
        if "MediosDePago" in sql:
            self.filas = [(503, " CBU503 ")]
        elif "PersonasRepositorio" in sql:
            self.filas = [
                (1, 10, "ICBC", "OK", None, None, None, Decimal("5500.00"), datetime(2026, 11, 11), 900, "CBU501"),
                (2, 11, "ICBC", "R03", None, None, None, Decimal("5500.00"), datetime(2026, 11, 11), 900, "CBU502"),
            ]
        else:
            self.filas = [(1, 501, "Zeta", "=1+1", 11111111, date(2026, 11, 1), "PAGADA", Decimal("5500.00")),
                          (2, 502, "Alfa", "Beto", 22222222, date(2026, 11, 1), "RECHAZADA", Decimal("5500.00"))]
            if "EXISTS" not in sql:
                self.filas.append((3, 503, "Medio", None, 33333333, date(2026, 11, 1), "PENDIENTE", Decimal("5500.00")))
        return self

    def fetchall(self):
        return self.filas


@pytest.fixture
def cursor(monkeypatch):
    falso = CursorFalso()

    @contextmanager
    def abrir():
        yield falso
    monkeypatch.setattr(servicio, "cursor_coopya", abrir)
    return falso


@pytest.fixture
def app():
    aplicacion = FastAPI()
    aplicacion.include_router(controller.router)
    aplicacion.dependency_overrides[obtener_perfil_verificado] = lambda: UserProfileResponse(id=7, usuario="ficticio")
    return aplicacion


@pytest.fixture
def api(app, cursor):
    return TestClient(app)


def test_ordena_por_persona_y_totaliza_por_estado(api, cursor):
    r = api.post(URL, json=FILTROS).json()
    assert [(f["apellido"], f["estado"]) for f in r["filas"]] == [("Alfa", "RECHAZADO"), ("Zeta", "COBRADO")]
    assert [(t["estado"], t["cuotas"], t["cobrado_centavos"]) for t in r["totales"]] == [
        ("COBRADO", 1, 550_000), ("RECHAZADO", 1, 0)]
    assert (r["total"], r["pagina"], r["paginas"]) == (2, 1, 1)
    assert all(p == (date(2026, 11, 1), date(2026, 12, 1)) for _, p in cursor.pedidos)
    assert not any(palabra in sql.upper() for sql, _ in cursor.pedidos for palabra in ("INSERT", "UPDATE", "DELETE", "EXEC"))


def test_filtra_por_estado_persona_y_varios_haberes(api, cursor):
    r = api.post(URL, json={**FILTROS, "estados": ["SIN_PRESENTAR"], "haber_desde": "2026-12", "haber_hasta": "2027-01"}).json()
    assert [(f["id_persona"], f["cbu"], f["nombre"]) for f in r["filas"]] == [(503, "CBU503", "")]
    assert cursor.pedidos[0][1] == (date(2026, 12, 1), date(2027, 2, 1))
    for buscar, esperado in (("alfa beto", [502]), ("11111111", [501]), ("502", [502]), ("nadie", [])):
        assert [f["id_persona"] for f in api.post(URL, json={**FILTROS, "buscar": buscar}).json()["filas"]] == esperado


def test_pagina_sin_pasarse_de_la_ultima(api, monkeypatch):
    monkeypatch.setattr(servicio, "POR_PAGINA", 1)
    r = api.post(URL, json={**FILTROS, "pagina": 99}).json()
    assert (r["pagina"], r["paginas"], r["total"], len(r["filas"])) == (2, 2, 2, 1)


@pytest.mark.parametrize("cambio", [
    {"servicios": []}, {"servicios": ["ASISTODO"]}, {"bancos": ["BAPRO"]}, {"estados": []}, {"estados": ["OTRO"]},
    {"haber_desde": "2026-12"}, {"haber_desde": "2025-11"}, {"haber_hasta": "2026-13"},
])
def test_rechaza_filtros_invalidos_sin_consultar(api, cursor, cambio):
    assert api.post(URL, json={**FILTROS, **cambio}).status_code == 422 and cursor.pedidos == []


def test_el_excel_guarda_cbu_y_nombres_como_texto(api):
    r = api.post(f"{URL}/excel", json=FILTROS)
    assert r.status_code == 200 and "spreadsheetml" in r.headers["content-type"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as libro:
        hoja, totales = (libro.read(f"xl/worksheets/sheet{n}.xml").decode() for n in (1, 2))
    assert "CBU501" in hoja and "=1+1" in hoja and "<f>" not in hoja and "R03 · Cuenta inexistente" in hoja
    assert "Cobrado" in totales


def test_exige_sesion_y_avisa_si_coopya_no_responde(app, api, monkeypatch):
    def caer():
        raise pyodbc.OperationalError("08001", "sin conexión con servidor-interno")
    monkeypatch.setattr(servicio, "cursor_coopya", caer)
    r = api.post(URL, json=FILTROS)
    assert r.status_code == 503 and "servidor-interno" not in r.text
    app.dependency_overrides.clear()
    assert [api.post(u, json=FILTROS).status_code for u in (URL, f"{URL}/excel")] == [401, 401]
