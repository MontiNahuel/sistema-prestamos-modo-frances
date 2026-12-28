"""Separación, control e imputación de respuestas ICBC, con datos ficticios."""

from io import BytesIO
import json
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.dialects import mssql
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import get_db

from app.features.auth.controller import obtener_perfil_verificado
from app.features.auth.schemas import UserProfileResponse
from app.features.imputaciones import cliente, controller, historial, historial_controller, repository
from app.features.imputaciones.cobros import planificar
from app.features.imputaciones.icbc import ArchivoInvalido, ListaRecibida, cbu_valido, separar
from app.features.imputaciones.model import OperacionImputacion, RegistroImputacion
from app.features.imputaciones.planilla import PlanillaInvalida, leer_planilla
from app.features.imputaciones.repository import Carga, CobroRegistrado, Cuota, Enviado, ListaEnviada
from app.features.imputaciones.service import armar_bloques, controlar

CABECERA = "1030000000007".ljust(200)
TOKEN = "00000000-0000-0000-0000-000000000001"
BASE = "/imputaciones/icbc"
VTO = "20261218"


def cbu(persona):
    return f"{persona:022d}"


def linea(lista=11029, orden=1, persona=501, importe=725000, resultado="OK", codigo="3700", reversa="", vto=VTO):
    texto = (f"2COB VARIAS{vto * 3}{codigo}{cbu(persona)}{importe:010d}"
             f"{f'{lista:06d}-{orden:06d}':<15}{persona:<22}{resultado:<3}{'0' * 22}{'0' * 8}{reversa}")
    return texto.ljust(200)


def archivo(*lineas, salto="\n"):
    total = sum(int(x[61:71]) for x in lineas)
    pie = f"9{len(lineas):08d}{total:014d}".ljust(200)
    return (salto.join([CABECERA, *lineas, pie]) + salto).encode()


def enviado(orden=1, persona=501, importe=725000, lista=11029, movimientos=1):
    return Enviado(f"{lista:06d}-{orden:06d}", persona, cbu(persona), importe, movimientos)


def presentacion(*registros, respuesta=False, vto=VTO):
    return ListaEnviada(len(registros), respuesta, vto, list(registros))


DOS = (linea(), linea(orden=2, persona=502, resultado="R10"))
DOS_ENVIADOS = (enviado(), enviado(orden=2, persona=502))


def test_separa_por_lista_sin_perder_ni_cambiar_registros():
    lineas = [linea(11041, 1, 601), *DOS, linea(11041, 2, 602, 100, "R03")]
    listas = separar(archivo(*lineas))
    assert [x.numero for x in listas] == [11029, 11041]
    partes = [x.contenido().decode().splitlines() for x in listas]
    assert sorted(l for p in partes for l in p[1:-1]) == sorted(lineas)
    for parte in partes:
        assert parte[0] == CABECERA
        assert all(len(l) == 200 for l in parte)
    assert partes[1][-1].rstrip() == "9" + "00000002" + "00000000725100"
    # Una lista separada se puede volver a leer y da exactamente lo mismo.
    assert separar(listas[0].contenido())[0].contenido() == listas[0].contenido()


def test_acepta_saltos_de_windows():
    assert separar(archivo(*DOS, salto="\r\n"))[0].contenido() == separar(archivo(*DOS))[0].contenido()


@pytest.mark.parametrize("contenido", [
    b"", b"hola\nque\ntal", archivo(*DOS)[:-202],
    b"\n".join(archivo(*DOS).split(b"\n")[:2] + archivo(*DOS).split(b"\n")[3:]),
    archivo(*DOS).replace(b"11029-000001", b"11029X000001"),
    archivo(*DOS).replace(b"OK ", b"   "),
    archivo(*DOS).replace(b"9000000020", b"9000000030"),
])
def test_rechaza_archivos_cortados_o_ilegibles(contenido):
    with pytest.raises(ArchivoInvalido):
        separar(contenido)


@pytest.mark.parametrize("lineas, enviada, estado, motivo", [
    (DOS, presentacion(*DOS_ENVIADOS), "LISTA", ""),
    (DOS, None, "NO_ESTA", "no tiene una presentación"),
    (DOS, presentacion(*DOS_ENVIADOS, enviado(3, 503)), "INCOMPLETA", "1 registro enviado quedó sin respuesta"),
    (DOS, presentacion(*DOS_ENVIADOS, respuesta=True), "YA_RESPONDIDA", "ya tiene una respuesta"),
    (DOS, presentacion(enviado(), enviado(2, 999)), "NO_COINCIDE", "1 registro no coincide"),
    (DOS, presentacion(enviado(), enviado(2, 502, 1)), "NO_COINCIDE", "1 registro no coincide"),
    (DOS, presentacion(enviado(), enviado(2, 502, movimientos=0)), "NO_COINCIDE", "único movimiento"),
    (DOS, presentacion(enviado(), enviado(2, 502, movimientos=2)), "NO_COINCIDE", "único movimiento"),
    (DOS, ListaEnviada(3, False, VTO, list(DOS_ENVIADOS)), "NO_COINCIDE", "inconsistentes"),
    ((DOS[0], DOS[0]), presentacion(*DOS_ENVIADOS), "NO_COINCIDE", "repetido"),
    ((linea(reversa="20261221"), DOS[1]), presentacion(*DOS_ENVIADOS), "NO_COINCIDE", "reversión"),
    ((linea(codigo="3200"), DOS[1]), presentacion(*DOS_ENVIADOS), "NO_COINCIDE", "reversión"),
])
def test_estado_de_la_lista(lineas, enviada, estado, motivo):
    control = controlar(separar(archivo(*lineas))[0], enviada)
    assert control.estado == estado
    assert motivo in " ".join(control.motivos)


def test_cbu_distinto_no_coincide():
    otro = Enviado("011029-000001", 501, cbu(777), 725000, 1)
    assert controlar(separar(archivo(linea()))[0], presentacion(otro)).estado == "NO_COINCIDE"


def test_resume_cobrados_y_rechazados():
    control = controlar(separar(archivo(*DOS))[0], presentacion(*DOS_ENVIADOS))
    assert (control.cobrados, control.cobrado_centavos, control.rechazados) == (1, 725000, 1)
    assert [(r.codigo, r.descripcion) for r in control.resultados] == [("OK", "Cobrado"), ("R10", "Falta de fondos")]


@pytest.mark.parametrize("faltante", [enviado(3, 503, movimientos=0), enviado(3, 503, None)])
def test_no_completa_lo_que_coopya_no_podria_imputar(api, coopya, faltante):
    coopya.enviadas = {11029: presentacion(*DOS_ENVIADOS, faltante)}
    assert imputar(api, archivo(*DOS), completar=True).status_code == 409 and coopya.pedidos == []
    # Sin completar, ese registro no se toca y no impide cargar lo recibido.
    assert imputar(api, archivo(*DOS)).status_code == 200


def test_reconoce_un_cbu_por_sus_digitos_verificadores():
    valido = "2850590940090418135201"  # ejemplo público, no es de una persona
    assert cbu_valido(valido)
    assert not any(cbu_valido(c) for c in ("2850590840090418135201", valido[:-1] + "2", valido[1:], "", "'" + valido[1:]))


def bloques_de(lineas, enviadas):
    listas = separar(archivo(*lineas))
    bloques = armar_bloques(listas, enviadas)
    # Pase lo que pase, ningún renglón del banco se pierde ni se duplica.
    assert sorted(r.linea for b in bloques for r in b.original.registros) == sorted(lineas)
    return [(b.control.numero_banco, b.control.numero, b.control.estado, b.control.recibidos) for b in bloques], bloques


def test_corrige_solo_el_numero_cuando_todo_lo_demas_coincide():
    """Dos listas vuelven con el mismo número: cada renglón va a la suya."""
    lineas = [linea(11019, 1, 700), linea(11019, 1, 501), linea(11019, 2, 502, resultado="R10")]
    enviadas = {11019: presentacion(enviado(1, 700, lista=11019)),
                11020: presentacion(enviado(1, 501, lista=11020), enviado(2, 502, lista=11020))}
    resumen, bloques = bloques_de(lineas, enviadas)
    assert resumen == [(11019, 11019, "LISTA", 1), (11019, 11020, "LISTA", 2)]
    corregida = bloques[1].lista.contenido().decode().splitlines()[1:-1]
    assert corregida == [l.replace("011019-", "011020-") for l in lineas[1:]]
    assert all(len(l) == 200 for l in corregida)
    assert "número 11019" in bloques[1].control.motivos[0]


@pytest.mark.parametrize("enviadas", [
    {11020: presentacion(*[enviado(lista=11020)], vto="20261217")},  # otra fecha: es otra presentación
    {11020: presentacion(enviado(lista=11020, importe=1))},
    {11020: presentacion(enviado(lista=11020, persona=9))},
    {11020: presentacion(enviado(orden=2, lista=11020))},
    {11020: presentacion(enviado(lista=11020)), 11021: presentacion(enviado(lista=11021))},  # dos posibles
])
def test_no_adivina_el_numero(enviadas):
    assert bloques_de([linea(11019)], enviadas)[0] == [(11019, 11019, "NO_ESTA", 1)]


def test_no_corrige_hacia_una_lista_que_ya_vino_o_ya_tiene_respuesta():
    enviadas = {11020: presentacion(enviado(lista=11020))}
    assert bloques_de([linea(11019), linea(11020)], enviadas)[0] == [
        (11019, 11019, "NO_ESTA", 1), (11020, 11020, "LISTA", 1)]
    enviadas = {11020: presentacion(enviado(lista=11020), respuesta=True)}
    assert bloques_de([linea(11019)], enviadas)[0] == [(11019, 11020, "YA_RESPONDIDA", 1)]


def test_una_diferencia_de_importe_se_revisa_y_no_pasa_a_cobro_manual():
    assert bloques_de(DOS, {11029: presentacion(enviado(), enviado(2, 502, 1))})[0] == [
        (11029, 11029, "NO_COINCIDE", 2)]


class CoopYaFalso:
    """Reemplaza el sitio y la base de CoopYa, y registra lo que se envía."""

    def __init__(self, monkeypatch):
        self.enviadas = {11029: presentacion(*DOS_ENVIADOS)}
        self.contestar = lambda: httpx.Response(200, json={"success": True, "message": "OK: 2 registros"})
        self.carga = Carga(2, 2)
        self.pedidos = []
        self.por_cbu = {cbu(601): {601}}
        self.por_documento = {}
        self.cuotas = {601: [Cuota(90, 601, "2026-11", 725000, "PENDIENTE")]}
        self.cobros = {}
        self.pendientes = {}
        self.cuotas_lista = {("011029-000001", 501): [Cuota(80, 501, "2026-11", 725000, "PAGADA")]}
        self.estado_cuota = "PAGADA"
        for nombre, funcion in {
            "obtener_enviadas": lambda numeros: {n: v for n, v in self.enviadas.items() if n in numeros},
            "listas_por_vencimiento": lambda fechas: [n for n, v in self.enviadas.items() if v.vencimiento in fechas],
            "obtener_carga": lambda numero: self.carga,
            "personas_por_cbu": lambda cbus: self.por_cbu,
            "personas_por_documento": lambda documentos: self.por_documento,
            "nombres": lambda personas: {p: (str(p), "FICTICIO") for p in personas},
            "cuotas_sociales": lambda personas: self.cuotas,
            "pendientes_por_cbu": lambda vencimientos, cbus, cuit: self.pendientes,
            "cuotas_de_lista": lambda numero: self.cuotas_lista,
            "buscar_cobro_manual": lambda persona, marca: self.cobros.get(marca),
            "estado_cuota": lambda cuota: self.estado_cuota,
        }.items():
            monkeypatch.setattr(repository, nombre, funcion)
        original = httpx.Client
        monkeypatch.setattr(cliente.httpx, "Client", lambda **k: original(
            transport=httpx.MockTransport(self._atender), follow_redirects=k["follow_redirects"]))

    def _atender(self, pedido):
        self.pedidos.append((pedido.url.path, pedido.read()))
        return self.contestar()

    def aceptar_cobros(self):
        """Contesta como CoopYa y guarda el movimiento con su motivo."""
        def contestar():
            motivo = json.loads(self.pedidos[-1][1])["motivo"]
            self.cobros[motivo[motivo.index("[SF-"):]] = CobroRegistrado(5000 + len(self.cobros), (90,))
            return httpx.Response(200, json={"ok": True, "id": 5000, "mensaje": "Movimiento registrado"})
        self.contestar = contestar


@pytest.fixture
def coopya(monkeypatch):
    return CoopYaFalso(monkeypatch)


@pytest.fixture
def db():
    motor = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for tabla in (OperacionImputacion.__table__, RegistroImputacion.__table__):
        tabla.create(motor)
    with Session(motor) as sesion:
        yield sesion


@pytest.fixture
def api(db):
    app = FastAPI()
    app.include_router(controller.router)
    app.include_router(historial_controller.router)
    app.dependency_overrides[obtener_perfil_verificado] = lambda: UserProfileResponse(id=7, usuario="ficticio")
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app, headers={"Authorization": f"Bearer {TOKEN}"})


def analizar(api, contenido):
    r = api.post(f"{BASE}/analizar", files={"archivo": ("r.txt", contenido)})
    assert r.status_code == 200
    return r.json()


def imputar(api, contenido=None, huella=None, base=None, completar=None):
    contenido = contenido or archivo(*DOS, linea(11041, 1, 601))
    huella = huella or analizar(api, contenido)["listas"][0]["huella"]
    return api.post(f"{BASE}/imputar", data={"huella": huella, "base": base or settings.COOPYA_DB_NAME,
                          **({} if completar is None else {"completar": str(completar).lower()})},
                    files={"archivo": ("carpeta/r.txt", contenido)})


def test_analizar_no_envia_nada_a_coopya(api, coopya, db):
    r = analizar(api, archivo(*DOS, linea(11041, 1, 601)))
    assert [(x["numero"], x["estado"]) for x in r["listas"]] == [(11029, "LISTA"), (11041, "NO_ESTA")]
    assert (r["registros"], r["cobrados"], r["destino"]["base"]) == (3, 2, settings.COOPYA_DB_NAME)
    assert coopya.pedidos == [] and db.scalars(select(OperacionImputacion)).all() == []


def registros(api, contenido, indice=0):
    huella = analizar(api, contenido)["listas"][indice]["huella"]
    r = api.post(f"{BASE}/registros", data={"huella": huella}, files={"archivo": ("r.txt", contenido)})
    assert r.status_code == 200
    return r.json()


def test_muestra_cada_registro_con_su_persona_y_su_cuota(api, coopya):
    coopya.enviadas = {11029: presentacion(*DOS_ENVIADOS, enviado(3, 503))}
    filas = registros(api, archivo(*DOS))
    assert [(f["id_persona"], f["resultado"], f["descripcion"], f["haber"], f["estado_cuota"]) for f in filas] == [
        (501, "OK", "Cobrado", "2026-11", "PAGADA"), (502, "R10", "Falta de fondos", None, None),
        (503, "", "Sin respuesta del banco · CBU inválido", None, None)]
    assert (filas[0]["nombre"], filas[0]["documento"], filas[0]["cbu"]) == ("FICTICIO", "501", cbu(501))
    assert coopya.pedidos == []


def test_sin_presentacion_la_persona_sale_del_cbu_y_no_del_numero_del_banco(api, coopya):
    coopya.por_cbu = {cbu(601): {44}, cbu(602): {1, 2}}
    filas = registros(api, archivo(linea(11041, 1, 601), linea(11041, 2, 602), linea(11041, 3, 603)))
    assert [(f["id_persona"], f["id_persona_banco"], f["documento"]) for f in filas] == [
        (44, 601, "44"), (None, 602, ""), (None, 603, "")]


def test_el_detalle_exige_la_lista_controlada(api, coopya):
    r = api.post(f"{BASE}/registros", data={"huella": "0" * 64}, files={"archivo": ("r.txt", archivo(*DOS))})
    assert r.status_code == 409


def test_descarga_una_lista_o_todas(api):
    contenido = archivo(*DOS, linea(11041, 1, 601))
    una = api.post(f"{BASE}/descargar", data={"lista": 11029}, files={"archivo": ("r.txt", contenido)})
    assert una.content == separar(contenido)[0].contenido()
    assert 'filename="RESPUESTA_11029.txt"' in una.headers["content-disposition"]
    todas = api.post(f"{BASE}/descargar", files={"archivo": ("r.txt", contenido)})
    with ZipFile(BytesIO(todas.content)) as z:
        assert z.namelist() == ["RESPUESTA_11029.txt", "RESPUESTA_11041.txt"]
    assert api.post(f"{BASE}/descargar", data={"lista": 5}, files={"archivo": ("r.txt", contenido)}).status_code == 404


def test_imputa_solo_la_lista_elegida_y_deja_constancia(api, coopya, db):
    r = imputar(api)
    assert r.status_code == 200
    assert r.json() == {"operacion": 1, "completa": True, "mensaje": "OK: 2 registros", "respuestas": 2, "imputados": 2}
    (ruta, cuerpo), = coopya.pedidos
    assert ruta == "/Procesos/CargarRespuestaIcbc"
    assert TOKEN.encode() in cuerpo and b'name="nroArchivo"\r\n\r\n11029' in cuerpo
    assert separar(archivo(*DOS))[0].contenido() in cuerpo
    assert b"011041-" not in cuerpo
    o = api.get("/imputaciones/historial/1").json()
    assert (o["tipo"], o["estado"], o["usuario"], o["archivo_nombre"]) == ("LISTA", "APLICADA", "ficticio", "r.txt")
    assert (o["registros"], o["cobrados"], len(o["movimientos"])) == (2, 1, 2)
    assert TOKEN not in api.get("/imputaciones/historial/1").text


def test_la_lista_renumerada_guarda_el_original_y_lo_enviado(api, coopya):
    contenido = archivo(linea(11019, 1, 501), linea(11019, 2, 502, resultado="R10"))
    coopya.enviadas = {11020: presentacion(enviado(1, 501, lista=11020), enviado(2, 502, lista=11020))}
    assert imputar(api, contenido).json()["completa"] is True
    assert b'name="nroArchivo"\r\n\r\n11020' in coopya.pedidos[0][1] and b"011019-" not in coopya.pedidos[0][1]
    ver = lambda v: api.get("/imputaciones/historial/1/archivo", params={"version": v}).content
    assert ver("original") == contenido
    assert ver("enviado") == contenido.replace(b"011019-", b"011020-")
    o = api.get("/imputaciones/historial/1").json()
    assert (o["lista_banco"], o["lista_coopya"]) == (11019, 11020)


INCOMPLETA = {11029: presentacion(enviado(), enviado(2, 503, 550000), enviado(3, 502))}
RECIBIDOS = (linea(), linea(orden=3, persona=502, resultado="R10"))


def test_la_incompleta_se_completa_como_no_procesada(api, coopya):
    coopya.enviadas, coopya.carga = INCOMPLETA, Carga(3, 3)
    contenido = archivo(*RECIBIDOS)
    r = imputar(api, contenido, completar=True)
    assert r.status_code == 200 and (r.json()["completa"], r.json()["respuestas"]) == (True, 3)
    (ruta, _), = coopya.pedidos
    assert ruta == "/Procesos/CargarRespuestaIcbc"
    ver = lambda v: api.get("/imputaciones/historial/1/archivo", params={"version": v}).content
    assert ver("original") == contenido  # lo del banco queda como vino
    lineas = ver("enviado").decode().splitlines()
    assert all(len(l) == 200 for l in lineas)
    assert (lineas[1], lineas[3]) == RECIBIDOS
    assert lineas[2][:133] == linea(orden=2, persona=503, importe=550000, resultado="NP")[:133]
    assert lineas[2][133:149].isspace()  # sin fecha de rechazo ni de reversa
    assert "SISTEMA FRANCES" in lineas[2]
    assert lineas[-1].rstrip() == "9" + "00000003" + "00000002000000"
    o = api.get("/imputaciones/historial/1").json()
    assert (o["tipo"], o["registros"], o["cobrados"]) == ("LISTA_COMPLETADA", 3, 1)
    assert [(m["id_persona"], m["resultado"]) for m in o["movimientos"]] == [(501, "OK"), (502, "R10"), (503, "NP")]


@pytest.mark.parametrize("carga, completa", [(Carga(2, 2), True), (Carga(3, 3), True), (Carga(1, 1), False), (Carga(3, 2), False)])
def test_por_defecto_envia_solo_lo_recibido(api, coopya, carga, completa):
    """Vale también si CoopYa responde por su cuenta los que faltan."""
    coopya.enviadas, coopya.carga = INCOMPLETA, carga
    contenido = archivo(*RECIBIDOS)
    assert imputar(api, contenido).json()["completa"] is completa
    assert contenido in coopya.pedidos[0][1] and b"NP " not in coopya.pedidos[0][1]
    o = api.get("/imputaciones/historial/1").json()
    assert (o["tipo"], o["registros"]) == ("LISTA_INCOMPLETA", 2) and "sólo lo recibido" in o["detalle"]


def test_si_coopya_no_acepta_parciales_lo_explica_y_permite_completar(api, coopya):
    coopya.enviadas, coopya.carga = INCOMPLETA, Carga(0, 0)
    aceptar = coopya.contestar
    coopya.contestar = lambda: httpx.Response(200, json={"success": False, "message": "Cantidad de registros no coincide."})
    r = imputar(api, archivo(*RECIBIDOS))
    assert r.status_code == 409
    assert "nada: Cantidad de registros no coincide. Podés elegir completar con NP" in r.json()["detail"]
    assert api.get("/imputaciones/historial/1").json()["estado"] == "RECHAZADA"
    coopya.contestar, coopya.carga = aceptar, Carga(3, 3)
    assert imputar(api, archivo(*RECIBIDOS), completar=True).json()["completa"] is True


def test_completar_no_cambia_una_lista_entera(api, coopya):
    assert imputar(api, archivo(*DOS), completar=True).json()["completa"] is True
    assert archivo(*DOS) in coopya.pedidos[0][1]
    assert api.get("/imputaciones/historial/1").json()["tipo"] == "LISTA"


def test_un_archivo_completado_no_se_puede_cargar_como_si_fuera_del_banco(api, coopya):
    coopya.enviadas = INCOMPLETA
    imputar(api, archivo(*RECIBIDOS), completar=True)
    enviado_ = api.get("/imputaciones/historial/1/archivo", params={"version": "enviado"}).content
    with pytest.raises(ArchivoInvalido):
        separar(enviado_)


@pytest.mark.parametrize("enviada", [
    None, presentacion(*DOS_ENVIADOS, respuesta=True), presentacion(enviado(), enviado(2, 502, 1)),
])
def test_no_envia_listas_que_no_estan_para_imputar(api, coopya, enviada):
    coopya.enviadas = {11029: enviada} if enviada else {}
    assert imputar(api).status_code == 409
    assert coopya.pedidos == []


def test_no_envia_si_cambio_el_archivo_o_el_destino(api, coopya):
    assert imputar(api, huella="0" * 64).status_code == 409
    assert imputar(api, base="OtraBase").status_code == 409
    assert coopya.pedidos == []


@pytest.mark.parametrize("respuesta, codigo, texto", [
    (httpx.Response(200, json={"success": False, "message": "Cantidad distinta"}), 409, "Cantidad distinta"),
    (httpx.Response(401, json={"ok": False}), 401, "sesión"),
    (httpx.Response(302, headers={"location": "/Login"}), 401, "sesión"),
    (httpx.Response(403, json={"ok": False}), 403, "permiso"),
])
def test_un_rechazo_queda_anotado_y_permite_reintentar(api, coopya, respuesta, codigo, texto):
    coopya.contestar, coopya.carga = lambda: respuesta, Carga(0, 0)
    r = imputar(api)
    assert r.status_code == codigo and texto in r.json()["detail"]
    assert api.get("/imputaciones/historial/1").json()["estado"] == "RECHAZADA"
    coopya.contestar, coopya.carga = lambda: httpx.Response(200, json={"success": True}), Carga(2, 2)
    assert imputar(api).json()["operacion"] == 2


def test_un_rechazo_que_igual_quedo_cargado_no_se_da_por_rechazado(api, coopya):
    coopya.contestar = lambda: httpx.Response(200, json={"success": False, "message": "Error al guardar archivo"})
    assert imputar(api).json()["completa"] is True
    assert api.get("/imputaciones/historial/1").json()["estado"] == "APLICADA"


def _corte():
    raise httpx.ReadTimeout("sin respuesta")


@pytest.mark.parametrize("contestar", [_corte, lambda: httpx.Response(500, text="error"), lambda: httpx.Response(200, text="<html>")])
def test_si_coopya_no_confirma_bloquea_hasta_verificar(api, coopya, db, contestar):
    coopya.contestar, coopya.carga = contestar, Carga(0, 0)
    r = imputar(api)
    assert r.status_code == 502 and "operación 1" in r.json()["detail"]
    assert imputar(api).status_code == 409 and len(coopya.pedidos) == 1  # no se reenvía a ciegas
    assert api.post("/imputaciones/historial/1/verificar").status_code == 409  # todavía puede estar en curso
    envejecer(db)
    coopya.carga = Carga(2, 2)
    assert api.post("/imputaciones/historial/1/verificar").json()["estado"] == "APLICADA"


def envejecer(db):
    db.query(OperacionImputacion).update({"inicio": historial.ahora() - historial_controller.ESPERA * 2})
    db.commit()


def test_verificar_libera_lo_que_coopya_no_tiene(api, coopya, db):
    coopya.contestar, coopya.carga = _corte, Carga(0, 0)
    imputar(api)
    envejecer(db)
    assert api.post("/imputaciones/historial/1/verificar").json()["estado"] == "RECHAZADA"
    coopya.contestar, coopya.carga = lambda: httpx.Response(200, json={"success": True}), Carga(2, 2)
    assert imputar(api).status_code == 200


def test_avisa_si_coopya_cargo_pero_no_imputo_todo(api, coopya):
    coopya.carga = Carga(2, 1)
    assert imputar(api).json()["completa"] is False
    assert api.get("/imputaciones/historial/1").json()["estado"] == "INCIERTA"


# ---- Cobros manuales ----

SUELTO = linea(11041, 1, 601)


def cobrar(api, contenido=None, claves=None):
    contenido = contenido or archivo(SUELTO)
    claves = claves or [c["clave"] for c in analizar(api, contenido)["cobros"]]
    r = api.post(f"{BASE}/cobros/imputar", data={"claves": claves, "base": settings.COOPYA_DB_NAME},
                 files={"archivo": ("r.txt", contenido)})
    assert r.status_code == 200
    return r.json()


def test_el_cbu_de_coopya_manda_sobre_el_numero_del_banco_y_la_planilla(coopya):
    coopya.por_cbu = {cbu(601): {44}}
    coopya.cuotas = {44: [Cuota(90, 44, "2026-11", 725000, "PENDIENTE")]}
    coopya.por_documento = {"999": {55}}
    c, = planificar(bloques_de([SUELTO], {})[1], {cbu(601): {"999"}}, set())
    assert (c.id_persona_banco, c.id_persona, c.identificado_por, c.estado) == (601, 44, "CBU_COOPYA", "PARA_IMPUTAR")


@pytest.mark.parametrize("por_cbu, planilla, por_documento, estado, origen", [
    ({}, {cbu(601): {"999"}}, {"999": {601}}, "PARA_IMPUTAR", "PLANILLA"),
    ({}, {}, {}, "REVISAR", None),
    ({}, {cbu(601): {"999"}}, {}, "REVISAR", None),
    ({}, {cbu(601): {"999"}}, {"999": {601, 602}}, "REVISAR", None),
    ({}, {cbu(601): {"999", "888"}}, {"999": {601}}, "REVISAR", None),
    ({cbu(601): {601, 602}}, {cbu(601): {"999"}}, {"999": {601}}, "REVISAR", None),
])
def test_sin_una_unica_persona_no_se_imputa(coopya, por_cbu, planilla, por_documento, estado, origen):
    coopya.por_cbu, coopya.por_documento = por_cbu, por_documento
    c, = planificar(bloques_de([SUELTO], {})[1], planilla, set())
    assert (c.estado, c.identificado_por) == (estado, origen)


@pytest.mark.parametrize("cuotas, estado, haber", [
    # Se cobró el importe viejo: va a la cuota que vale eso, no a la del último haber.
    ([("2026-11", 725000, "PENDIENTE"), ("2026-10", 550000, "PENDIENTE")], "PARA_IMPUTAR", "2026-10"),
    ([("2026-11", 550000, "PENDIENTE"), ("2026-10", 550000, "PENDIENTE")], "PARA_IMPUTAR", "2026-11"),
    ([("2026-12", 550000, "PENDIENTE")], "REVISAR", None),  # un haber que todavía no se cobraba
    ([("2026-11", 725000, "PENDIENTE")], "REVISAR", None),
    ([("2026-11", 550000, "EN_PROCESO"), ("2026-10", 550000, "PENDIENTE")], "EN_ESPERA", "2026-11"),
])
def test_elige_una_cuota_impaga_del_mismo_importe(coopya, cuotas, estado, haber):
    coopya.cuotas = {601: [Cuota(i, 601, *c) for i, c in enumerate(cuotas, 90)]}
    c, = planificar(bloques_de([linea(11041, 1, 601, 550000)], {})[1], {}, set())
    assert (c.estado, c.haber) == (estado, haber)


def test_dos_cobros_no_usan_la_misma_cuota(coopya):
    lineas = [linea(131202, 1, 601, vto="20261205"), linea(131203, 1, 601, vto="20261211")]
    primero, segundo = planificar(bloques_de(lineas, {})[1], {}, set())
    assert (primero.estado, primero.repetido_con) == ("PARA_IMPUTAR", "131203 (11/12)")
    assert (segundo.estado, segundo.id_cuota, segundo.repetido_con) == ("SEGUNDO_COBRO", None, "131202 (05/12)")


def test_no_cobra_a_mano_lo_que_coopya_presento_con_otro_numero(api, coopya):
    """Mismo CBU, importe y vencimiento en una lista sin responder: puede ser el mismo débito."""
    coopya.pendientes = {(cbu(601), VTO, 725000): {10990}}
    c, = planificar(bloques_de([SUELTO], {})[1], {}, set())
    assert (c.estado, c.id_cuota) == ("OTRA_LISTA", None) and "10990" in c.motivo
    assert cobrar(api)["resultados"][0]["estado"] == "OMITIDO" and coopya.pedidos == []


def test_una_lista_anulada_no_frena_el_cobro(coopya):
    coopya.pendientes = {(cbu(601), VTO, 725000): {10991}}
    c, = planificar(bloques_de([SUELTO], {})[1], {}, set())
    assert c.estado == "PARA_IMPUTAR"


@pytest.mark.parametrize("cuit, listas", [("30000000001", {5}), ("30000000002", {6}), ("", {5, 6})])
def test_solo_mira_las_listas_del_mismo_cuit(monkeypatch, cuit, listas):
    """Sin CUIT en el archivo no se descarta nada: ante la duda, se frena."""
    filas = [(5, "30000000001", VTO, cbu(601), "0000725000"), (6, "30000000002", VTO, cbu(601), "0000725000")]
    monkeypatch.setattr(repository, "_en_grupos", lambda sql, valores: filas)
    assert repository.pendientes_por_cbu([VTO], {cbu(601)}, cuit) == {(cbu(601), VTO, 725000): listas}


def test_lee_el_cuit_de_la_cabecera():
    assert ListaRecibida(1, "1030000000001".ljust(200)).cuit == "30000000001"
    assert ListaRecibida(1, "10".ljust(200)).cuit == ""


def test_si_la_otra_lista_ya_trajo_su_respuesta_es_otro_cobro(coopya):
    coopya.pendientes = {(cbu(601), VTO, 725000): {10992}}
    lineas = [SUELTO, linea(10992, 1, 601, resultado="R10")]
    c, = planificar(bloques_de(lineas, {10992: presentacion(enviado(1, 601, lista=10992))})[1], {}, set())
    assert c.estado == "PARA_IMPUTAR"


def test_los_rechazos_y_reversiones_no_generan_cobros(coopya):
    lineas = [linea(11041, 1, 601, resultado="R10"), linea(11041, 2, 601, codigo="3200")]
    assert planificar(bloques_de(lineas, {})[1], {}, set()) == []


def test_registra_el_cobro_manual_una_sola_vez(api, coopya):
    coopya.aceptar_cobros()
    clave = analizar(api, archivo(SUELTO))["cobros"][0]["clave"]
    r = cobrar(api)
    assert [x["estado"] for x in r["resultados"]] == ["APLICADA"] and r["detenido"] is False
    (ruta, cuerpo), = coopya.pedidos
    datos = json.loads(cuerpo)
    assert ruta == "/Personas/RegistrarMovimientoManual"
    assert {k: datos[k] for k in ("idPersona", "tipoMovimiento", "concepto", "importePesos", "periodoCubierto", "idCuota",
                                  "productoCuota", "token")} == {
        "idPersona": 601, "tipoMovimiento": "PAGO_MANUAL", "concepto": "CUOTA_SOCIAL", "importePesos": 7250.0,
        "periodoCubierto": "2026-11-01", "idCuota": 90, "productoCuota": "CS", "token": TOKEN}
    assert "18/12/2026" in datos["motivo"] and "011041-000001" in datos["motivo"] and len(datos["motivo"]) <= 460
    assert cbu(601) not in datos["motivo"]
    movimiento = api.get("/imputaciones/historial/1").json()["movimientos"][0]
    assert (movimiento["id_persona"], movimiento["haber"], movimiento["id_movimiento"]) == (601, "2026-11", 5000)
    # Otra vez el mismo cobro, incluso dentro de otro archivo: no se envía.
    assert analizar(api, archivo(SUELTO, *DOS))["cobros"][0]["estado"] == "IMPUTADO"
    assert cobrar(api, claves=[clave])["resultados"][0]["estado"] == "OMITIDO"
    assert len(coopya.pedidos) == 1


TARDIO = archivo(linea(orden=2, persona=503, importe=550000))


def completar(api, coopya, estado="RECHAZADA", importe=550000):
    """Deja la lista completada y a CoopYa con su respuesta cargada."""
    coopya.enviadas, coopya.carga = INCOMPLETA, Carga(3, 3)
    assert imputar(api, archivo(*RECIBIDOS), completar=True).status_code == 200
    coopya.enviadas = {11029: ListaEnviada(3, True, VTO, INCOMPLETA[11029].registros)}
    coopya.cuotas_lista = {("011029-000002", 503): [Cuota(70, 503, "2026-12", importe, estado)]}
    coopya.pedidos.clear()


def test_el_cobro_que_llega_despues_paga_la_misma_cuota_una_sola_vez(api, coopya):
    completar(api, coopya)
    c, = analizar(api, TARDIO)["cobros"]
    assert (c["estado"], c["id_persona"], c["identificado_por"], c["id_cuota"], c["haber"]) == (
        "PARA_IMPUTAR", 503, "LISTA", 70, "2026-12")
    coopya.aceptar_cobros()
    assert [x["estado"] for x in cobrar(api, TARDIO)["resultados"]] == ["APLICADA"]
    datos = json.loads(coopya.pedidos[0][1])
    assert (datos["idPersona"], datos["idCuota"], datos["importePesos"]) == (503, 70, 5500.0)
    assert analizar(api, TARDIO)["cobros"][0]["estado"] == "IMPUTADO"
    assert cobrar(api, TARDIO)["resultados"][0]["estado"] == "OMITIDO" and len(coopya.pedidos) == 1


@pytest.mark.parametrize("cuota, importe, estado", [
    ("PAGADA", 550000, "SEGUNDO_COBRO"), ("EN_PROCESO", 550000, "EN_ESPERA"),
    ("INACTIVA", 550000, "REVISAR"), ("RECHAZADA", 725000, "REVISAR"),
])
def test_el_cobro_tardio_no_se_registra_si_la_cuota_no_esta_clara(api, coopya, cuota, importe, estado):
    completar(api, coopya, cuota, importe)
    assert analizar(api, TARDIO)["cobros"][0]["estado"] == estado
    assert cobrar(api, TARDIO)["resultados"][0]["estado"] == "OMITIDO" and coopya.pedidos == []


def test_lo_que_ya_se_imputo_o_vuelve_rechazado_no_es_un_cobro_tardio(api, coopya):
    completar(api, coopya)
    rechazo = linea(orden=2, persona=503, importe=550000, resultado="R10")
    assert analizar(api, archivo(RECIBIDOS[0], rechazo))["cobros"] == []


def test_no_repite_un_cobro_hecho_desde_otra_instalacion(api, coopya, db):
    coopya.aceptar_cobros()
    cobrar(api)
    db.query(RegistroImputacion).delete()
    db.query(OperacionImputacion).delete()
    db.commit()
    assert "ya tenía este cobro" in cobrar(api)["resultados"][0]["mensaje"]
    assert len(coopya.pedidos) == 1


@pytest.mark.parametrize("contestar, estado", [
    (lambda: httpx.Response(200, json={"ok": False, "mensaje": "Sin cuota"}), "RECHAZADA"),
    (lambda: httpx.Response(200, json={"ok": False, "error": "Error al registrar"}), "INCIERTA"),
    (lambda: httpx.Response(200, json={"ok": True, "id": 0, "mensaje": ""}), "INCIERTA"),
    (_corte, "INCIERTA"),
])
def test_se_detiene_en_el_primer_cobro_sin_confirmar(api, coopya, contestar, estado):
    coopya.contestar = contestar
    coopya.por_cbu = {cbu(601): {601}, cbu(602): {602}}
    coopya.cuotas = {p: [Cuota(p, p, "2026-11", 725000, "PENDIENTE")] for p in (601, 602)}
    r = cobrar(api, archivo(SUELTO, linea(11041, 2, 602)))
    assert [x["estado"] for x in r["resultados"]] == [estado] and r["detenido"] is True
    assert len(coopya.pedidos) == 1
    assert api.get("/imputaciones/historial/1").json()["estado"] == estado


def test_avisa_si_la_cuota_no_quedo_pagada(api, coopya):
    coopya.aceptar_cobros()
    coopya.estado_cuota = "PENDIENTE"
    r = cobrar(api)
    assert r["resultados"][0]["estado"] == "INCIERTA" and "no quedó pagada" in r["resultados"][0]["mensaje"]


def test_historial_filtra_exporta_y_no_se_puede_modificar(api, coopya):
    coopya.aceptar_cobros()
    lineas = [linea(131202, 1, 601, vto="20261205"), linea(131203, 1, 601, vto="20261211")]
    cobrar(api, archivo(*lineas))
    buscar = lambda **f: api.get("/imputaciones/historial", params=f).json()["total"]
    assert (buscar(), buscar(tipo="LISTA"), buscar(buscar=601), buscar(buscar=9), buscar(repetidos=True)) == (1, 0, 1, 0, 1)
    assert buscar(desde="2020-01-01", hasta="2020-01-02") == 0
    csv = api.get("/imputaciones/historial/exportar", params={"repetidos": True}).content.decode("utf-8-sig")
    assert len(csv.splitlines()) == 2 and "131203 (11/12)" in csv and "7250,00" in csv
    for metodo in ("put", "patch", "delete"):
        assert getattr(api, metodo)("/imputaciones/historial/1").status_code == 405


def libro(*hojas):
    salida = BytesIO()
    with ZipFile(salida, "w") as z:
        for n, filas in enumerate(hojas, 1):
            xml = "".join(f'<row r="{f}">' + "".join(
                f'<c r="{"ABCDEFG"[c]}{f}" t="inlineStr"><is><t>{v}</t></is></c>' for c, v in enumerate(fila)) + "</row>"
                for f, fila in enumerate(filas, 1))
            z.writestr(f"xl/worksheets/sheet{n}.xml",
                       f'<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>{xml}</sheetData></worksheet>')
    return salida.getvalue()


def test_lee_cbu_y_documento_de_todas_las_hojas():
    contenido = libro([("ID", "DOCUMENTO", "DESCUENTO"), ("1", "01234567", f"Nº {cbu(601)}")],
                      [("CBU", "DNI"), (cbu(602), "7654321"), (cbu(603), "0"), ("011", "7654321")])
    assert leer_planilla(contenido) == {cbu(601): {"1234567"}, cbu(602): {"7654321"}}
    for malo in (b"no es excel", libro([("A", "B"), ("1", "2")])):
        with pytest.raises(PlanillaInvalida):
            leer_planilla(malo)


def test_el_historial_usa_sintaxis_de_sql_server(coopya):
    """SQLite acepta «vigente IS 1»; SQL Server no."""
    consultas = []

    class Sesion:
        def scalars(self, consulta):
            consultas.append(str(consulta.compile(dialect=mssql.dialect())))
            return []

    historial.claves_vigentes(Sesion(), separar(archivo(*DOS))[0].registros)
    assert "vigente = 1" in consultas[0] and " IS " not in consultas[0]


def test_exige_sesion_verificada():
    app = FastAPI()
    app.include_router(controller.router)
    app.include_router(historial_controller.router)
    r = TestClient(app).post(f"{BASE}/analizar", files={"archivo": ("r.txt", archivo(*DOS))})
    assert r.status_code == 401
    assert TestClient(app).get("/imputaciones/historial").status_code == 401
