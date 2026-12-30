"""Salto entre este sistema y la Ticketera. No usa la red ni la base real."""

from datetime import timedelta
import re

from fastapi import HTTPException
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import get_db
from app.features.auth.controller import get_auth_service
from app.features.auth.schemas import UserProfileResponse
from app.features.sso import service as sso
from app.features.sso.model import SsoTicket, ahora
from app.features.sso.sistemas import sistemas_habilitados
from main import app

SECRETO = "s" * 40
SESION = "11111111-2222-3333-4444-555555555555"
OTRA_SESION = "99999999-2222-3333-4444-555555555555"
USUARIOS = {SESION: "operadora", OTRA_SESION: "otra_persona"}
RUTA = "/api/v1/auth/sso"
CON_SESION = {"Authorization": f"Bearer {SESION}"}
ENTRE_SERVIDORES = {"Authorization": f"Bearer {SECRETO}"}


class AuthFalso:
    """Reconoce sólo las sesiones de USUARIOS, como lo haría CoopYa."""

    def obtener_perfil_por_token(self, token):
        usuario = USUARIOS.get(token.removeprefix("Bearer "))
        if not usuario:
            raise HTTPException(401, "Sesión expirada o token inválido en CoopYa.")
        return UserProfileResponse(id=1, usuario=usuario)


@pytest.fixture
def db():
    motor = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SsoTicket.__table__.create(motor)
    with sessionmaker(bind=motor)() as sesion:
        yield sesion
    motor.dispose()


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setattr(settings, "COOPYA_DB_ENABLED", True)
    monkeypatch.setattr(settings, "SSO_TICKETERA_URL", "https://ticketera.ejemplo.test/")
    monkeypatch.setattr(settings, "SSO_TICKETERA_SECRET", SECRETO)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_auth_service] = AuthFalso
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def origen(monkeypatch):
    """Simula la respuesta de la Ticketera al canje y registra lo que se le pidió."""
    pedidos = []

    def responder(status=200, cuerpo=None, error=None):
        def post(url, **kwargs):
            pedidos.append((url, kwargs))
            if error:
                raise error
            return httpx.Response(status, json=cuerpo)

        monkeypatch.setattr(sso.httpx, "post", post)
        return pedidos

    return responder


def emitir(client) -> str:
    respuesta = client.post(f"{RUTA}/ir/ticketera", headers=CON_SESION)
    assert respuesta.status_code == 200
    return re.search(r"#ticket=([^&]+)&", respuesta.json()["url"]).group(1)


def canjear(client, ticket, sistema="ticketera", headers=ENTRE_SERVIDORES):
    return client.post(f"{RUTA}/canjear", json={"ticket": ticket, "sistema": sistema}, headers=headers)


def ingresar(client, origen="ticketera", headers=None):
    return client.post(f"{RUTA}/ingresar", json={"ticket": "t" * 43, "origen": origen}, headers=headers)


def test_lista_los_sistemas_sin_mostrar_el_secreto(client):
    respuesta = client.get(f"{RUTA}/sistemas", headers=CON_SESION)
    assert respuesta.json() == [{"clave": "ticketera", "nombre": "Ticketera"}]
    assert SECRETO not in repr(sistemas_habilitados())


def test_el_salto_lleva_el_pase_y_nunca_la_sesion(client, db):
    respuesta = client.post(f"{RUTA}/ir/ticketera", headers=CON_SESION)
    url = respuesta.json()["url"]
    assert re.fullmatch(
        r"https://ticketera\.ejemplo\.test/sso#ticket=[\w-]{43}&origen=administracionextra", url
    )
    assert SESION not in url
    assert respuesta.headers["cache-control"] == "no-store"
    assert respuesta.headers["referrer-policy"] == "no-referrer"

    guardado = db.scalars(select(SsoTicket)).one()
    ticket = re.search(r"#ticket=([^&]+)", url).group(1)
    assert ticket not in guardado.huella and SESION not in guardado.sesion_cifrada
    assert guardado.expira_en - ahora() <= timedelta(seconds=30)


def test_el_pase_se_canjea_una_sola_vez(client, db):
    ticket = emitir(client)
    primera = canjear(client, ticket)
    assert primera.json() == {"usuario": "operadora", "token_central": SESION}
    assert primera.headers["cache-control"] == "no-store"
    assert canjear(client, ticket).status_code == 400
    assert db.scalars(select(SsoTicket)).all() == []


def test_rechaza_un_pase_vencido_y_despues_lo_borra(client, db):
    ticket = emitir(client)
    guardado = db.scalars(select(SsoTicket)).one()
    guardado.expira_en = ahora() - timedelta(seconds=1)
    db.commit()
    assert canjear(client, ticket).status_code == 400
    emitir(client)
    assert len(db.scalars(select(SsoTicket)).all()) == 1


def test_rechaza_un_pase_de_otro_destino(client, db):
    ticket = emitir(client)
    guardado = db.scalars(select(SsoTicket)).one()
    guardado.destino = "otro"
    db.commit()
    assert canjear(client, ticket).status_code == 400
    assert len(db.scalars(select(SsoTicket)).all()) == 1


@pytest.mark.parametrize(
    "sistema, headers",
    [
        ("ticketera", {"Authorization": "Bearer " + "x" * 40}),
        ("ticketera", {}),
        ("desconocido", ENTRE_SERVIDORES),
    ],
)
def test_solo_canjea_un_sistema_autorizado(client, sistema, headers):
    ticket = emitir(client)
    assert canjear(client, ticket, sistema, headers).status_code == 401
    assert canjear(client, ticket).status_code == 200


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer vencida"}])
def test_sin_sesion_no_hay_salto(client, headers):
    assert client.get(f"{RUTA}/sistemas", headers=headers).status_code == 401
    assert client.post(f"{RUTA}/ir/ticketera", headers=headers).status_code == 401


def test_no_salta_a_un_sistema_desconocido(client):
    assert client.post(f"{RUTA}/ir/otro", headers=CON_SESION).status_code == 404


@pytest.mark.parametrize(
    "url, secreto",
    [
        ("", ""),
        ("https://ticketera.ejemplo.test", ""),
        ("https://ticketera.ejemplo.test", "corto"),
        ("", SECRETO),
        ("http://ticketera.ejemplo.test", SECRETO),
        ("https://usuario:clave@ticketera.ejemplo.test", SECRETO),
        ("https://ticketera.ejemplo.test/ruta", SECRETO),
    ],
)
def test_sin_configuracion_completa_todo_queda_deshabilitado(client, monkeypatch, url, secreto):
    monkeypatch.setattr(settings, "SSO_TICKETERA_URL", url)
    monkeypatch.setattr(settings, "SSO_TICKETERA_SECRET", secreto)
    assert client.get(f"{RUTA}/sistemas", headers=CON_SESION).json() == []
    assert client.post(f"{RUTA}/ir/ticketera", headers=CON_SESION).status_code == 404
    assert canjear(client, "t" * 43, headers={"Authorization": f"Bearer {secreto}"}).status_code == 401
    assert ingresar(client).status_code == 404


def test_ingresa_con_la_sesion_del_origen_y_no_con_la_del_navegador(client, origen):
    pedidos = origen(cuerpo={"usuario": "quien-sea", "token_central": SESION})
    respuesta = ingresar(client, headers={"Authorization": f"Bearer {OTRA_SESION}"})
    assert respuesta.json() == {"token": SESION}
    assert respuesta.headers["cache-control"] == "no-store"
    [(url, pedido)] = pedidos
    assert url == "https://ticketera.ejemplo.test/api/v1/auth/sso/canjear"
    assert pedido["json"] == {"ticket": "t" * 43, "sistema": "administracionextra"}
    assert pedido["headers"] == ENTRE_SERVIDORES
    assert pedido["timeout"] == 10


@pytest.mark.parametrize("usuario", ["operador_dev", "operador_local", "test_operator"])
def test_ingresar_rechaza_los_usuarios_de_desarrollo(client, origen, monkeypatch, usuario):
    monkeypatch.setitem(USUARIOS, SESION, usuario)
    origen(cuerpo={"usuario": usuario, "token_central": SESION})
    assert ingresar(client).status_code == 401


def test_ingresar_rechaza_una_sesion_que_coopya_no_reconoce(client, origen):
    origen(cuerpo={"usuario": "operadora", "token_central": "vencida"})
    assert ingresar(client).status_code == 401


def test_ingresar_exige_poder_verificar_en_coopya(client, origen, monkeypatch):
    monkeypatch.setattr(settings, "COOPYA_DB_ENABLED", False)
    origen(cuerpo={"usuario": "operadora", "token_central": SESION})
    assert ingresar(client).status_code == 503


def test_ingresar_no_muestra_el_detalle_tecnico_si_falla_coopya(client, origen, monkeypatch):
    def fallar(self, token):
        raise HTTPException(502, "Error al verificar: servidor interno")

    monkeypatch.setattr(AuthFalso, "obtener_perfil_por_token", fallar)
    origen(cuerpo={"usuario": "operadora", "token_central": SESION})
    respuesta = ingresar(client)
    assert respuesta.status_code == 503
    assert "servidor interno" not in respuesta.text


@pytest.mark.parametrize(
    "status, cuerpo",
    [(400, {}), (401, {}), (500, {}), (200, {}), (200, []), (200, {"token_central": ""}), (200, {"token_central": None})],
)
def test_ingresar_rechaza_un_canje_fallido(client, origen, status, cuerpo):
    origen(status, cuerpo)
    assert ingresar(client).status_code == 400


def test_ingresar_avisa_si_no_llega_al_origen_sin_registrar_el_pase(client, origen, caplog):
    origen(error=httpx.ConnectError("sin conexión"))
    assert ingresar(client).status_code == 502
    assert "t" * 43 not in caplog.text and SECRETO not in caplog.text


def test_ingresar_no_llama_a_un_origen_desconocido(client, origen):
    pedidos = origen()
    assert ingresar(client, origen="https://malicioso.test").status_code == 404
    assert pedidos == []
