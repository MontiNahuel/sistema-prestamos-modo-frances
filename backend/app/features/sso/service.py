"""Emite, canjea y recibe pases de un solo uso entre los sistemas de la empresa."""

import base64
from datetime import timedelta
import hashlib
import hmac
import logging
import secrets
from typing import Tuple

from cryptography.fernet import Fernet
from fastapi import HTTPException
import httpx
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.features.sso.model import SsoTicket, ahora
from app.features.sso.sistemas import SistemaSso, buscar_sistema

logger = logging.getLogger(__name__)

# Clave con la que los otros sistemas identifican a éste
CLAVE_PROPIA = "administracionextra"
DURACION_PASE = timedelta(seconds=30)
PASE_INVALIDO = "El pase venció o ya se usó."


def _huella(ticket: str) -> str:
    return hashlib.sha256(f"huella:{ticket}".encode()).hexdigest()


def _cifrador(ticket: str) -> Fernet:
    """La clave sale del propio pase: quien lea la base sin tener el código no puede abrir la sesión."""
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"cifrado:{ticket}".encode()).digest()))


def emitir_pase(db: Session, sistema: SistemaSso, usuario: str, token_central: str) -> str:
    ticket = secrets.token_urlsafe(32)
    db.execute(
        delete(SsoTicket).where(SsoTicket.expira_en <= ahora()).execution_options(synchronize_session=False)
    )
    db.add(
        SsoTicket(
            huella=_huella(ticket),
            destino=sistema.clave,
            usuario=usuario,
            sesion_cifrada=_cifrador(ticket).encrypt(token_central.encode()).decode(),
            expira_en=ahora() + DURACION_PASE,
        )
    )
    db.commit()
    return ticket


def autenticar_sistema(clave: str, secreto: str) -> SistemaSso:
    """Identifica al sistema que llama por su secreto compartido."""
    sistema = buscar_sistema(clave)
    if not sistema or not hmac.compare_digest(secreto.encode(), sistema.secreto.encode()):
        raise HTTPException(401, "Sistema no autorizado para canjear pases.")
    return sistema


def canjear_pase(db: Session, sistema: SistemaSso, ticket: str) -> Tuple[str, str]:
    """Devuelve usuario y sesión. Valida y borra en una sola operación, para que el pase no se use dos veces."""
    fila = db.execute(
        delete(SsoTicket)
        .where(
            SsoTicket.huella == _huella(ticket),
            SsoTicket.destino == sistema.clave,
            SsoTicket.expira_en > ahora(),
        )
        .returning(SsoTicket.usuario, SsoTicket.sesion_cifrada)
        .execution_options(synchronize_session=False)
    ).first()
    db.commit()
    if not fila:
        raise HTTPException(400, PASE_INVALIDO)
    return fila.usuario, _cifrador(ticket).decrypt(fila.sesion_cifrada.encode()).decode()


def canjear_en_origen(sistema: SistemaSso, ticket: str) -> str:
    """Canjea, contra el sistema que lo emitió, un pase que trajo el navegador. Devuelve la sesión central."""
    try:
        respuesta = httpx.post(
            f"{sistema.url}/api/v1/auth/sso/canjear",
            json={"ticket": ticket, "sistema": CLAVE_PROPIA},
            headers={"Authorization": f"Bearer {sistema.secreto}"},
            timeout=10.0,
        )
    except httpx.HTTPError as exc:
        logger.error("[SSO] Error de red canjeando un pase de '%s': %s", sistema.clave, type(exc).__name__)
        raise HTTPException(502, f"No se pudo conectar con {sistema.nombre}.")

    if respuesta.status_code != 200:
        # Un 400 es un pase vencido o usado; cualquier otro código es un problema de configuración
        if respuesta.status_code != 400:
            logger.error("[SSO] '%s' respondió %s al canjear un pase", sistema.clave, respuesta.status_code)
        raise HTTPException(400, PASE_INVALIDO)

    try:
        token = respuesta.json()["token_central"]
    except (ValueError, KeyError, TypeError):
        token = None
    if not isinstance(token, str) or not token.strip():
        logger.error("[SSO] '%s' devolvió una respuesta inesperada al canjear un pase", sistema.clave)
        raise HTTPException(400, PASE_INVALIDO)
    return token.strip()
