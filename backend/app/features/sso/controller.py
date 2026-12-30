import logging
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.controller import get_auth_service, obtener_perfil_verificado, verificar_sesion
from app.features.auth.schemas import UserProfileResponse
from app.features.auth.service import AuthService
from app.features.sso import service as sso
from app.features.sso.schemas import (
    CanjeRequest,
    CanjeResponse,
    IngresoRequest,
    IngresoResponse,
    SaltoResponse,
    SistemaResponse,
)
from app.features.sso.sistemas import buscar_sistema, sistemas_habilitados

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth/sso", tags=["SSO entre sistemas"])


def sin_guardar(response: Response) -> None:
    """Evita que el navegador o un intermediario guarden o reenvíen el pase o la sesión."""
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"


@router.get("/sistemas", response_model=List[SistemaResponse], summary="Sistemas a los que se puede saltar")
def listar_sistemas(perfil: UserProfileResponse = Depends(obtener_perfil_verificado)):
    return [SistemaResponse(clave=s.clave, nombre=s.nombre) for s in sistemas_habilitados()]


@router.post(
    "/ir/{clave}",
    response_model=SaltoResponse,
    dependencies=[Depends(sin_guardar)],
    summary="Emitir un pase y devolver la dirección que abre el otro sistema",
)
def ir_a_sistema(
    clave: str,
    perfil: UserProfileResponse = Depends(obtener_perfil_verificado),
    authorization: Optional[str] = Header(None),
    x_token: Optional[str] = Header(None, alias="X-Auth-Token"),
    db: Session = Depends(get_db),
):
    """El pase va después del '#' para que no llegue a los registros de ningún servidor."""
    sistema = buscar_sistema(clave)
    if not sistema:
        raise HTTPException(404, "Ese sistema no está disponible.")
    # La misma sesión que verificó obtener_perfil_verificado
    token = AuthService.limpiar_token(authorization if authorization is not None else x_token)
    ticket = sso.emitir_pase(db, sistema, perfil.usuario, token)
    return SaltoResponse(url=f"{sistema.url}/sso#ticket={ticket}&origen={sso.CLAVE_PROPIA}")


@router.post(
    "/canjear",
    response_model=CanjeResponse,
    dependencies=[Depends(sin_guardar)],
    summary="Canjear un pase emitido por este sistema (sólo entre servidores)",
)
def canjear(payload: CanjeRequest, authorization: str = Header(default=""), db: Session = Depends(get_db)):
    sistema = sso.autenticar_sistema(payload.sistema, authorization.removeprefix("Bearer ").strip())
    usuario, token = sso.canjear_pase(db, sistema, payload.ticket)
    return CanjeResponse(usuario=usuario, token_central=token)


@router.post(
    "/ingresar",
    response_model=IngresoResponse,
    dependencies=[Depends(sin_guardar)],
    summary="Iniciar sesión con un pase emitido por otro sistema",
)
def ingresar(payload: IngresoRequest, auth: AuthService = Depends(get_auth_service)):
    """Ignora la sesión que mande el navegador: vale sólo la que entrega el sistema de origen, ya verificada."""
    sistema = buscar_sistema(payload.origen)
    if not sistema:
        raise HTTPException(404, "Ese sistema no está disponible.")
    token = sso.canjear_en_origen(sistema, payload.ticket)
    try:
        verificar_sesion(auth, token)
    except HTTPException as exc:
        if exc.status_code < 500:
            raise
        logger.error("[SSO] No se pudo verificar la sesión recibida de '%s': %s", sistema.clave, exc.detail)
        raise HTTPException(503, "No se pudo verificar la sesión en CoopYa.")
    return IngresoResponse(token=token)
