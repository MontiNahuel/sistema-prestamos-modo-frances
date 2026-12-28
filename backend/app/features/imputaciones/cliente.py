"""Envíos a los endpoints de imputación de CoopYa. No reintentan: mueven pagos."""

import httpx

from app.core.config import settings


class ImputacionRechazada(RuntimeError):
    """CoopYa contestó que no aplicó la respuesta."""

    def __init__(self, mensaje: str, status_code: int = 409):
        super().__init__(mensaje)
        self.status_code = status_code


class ImputacionIncierta(RuntimeError):
    """No hubo una contestación clara: el envío pudo haberse aplicado o no."""


def _enviar(ruta: str, permiso: str, **cuerpo) -> httpx.Response:
    """Hace el envío y separa lo que CoopYa rechazó de lo que no se sabe si aplicó."""
    try:
        with httpx.Client(verify=False, timeout=120, follow_redirects=False) as cliente:
            respuesta = cliente.post(f"{settings.COOPYA_BASE_URL.rstrip('/')}{ruta}",
                                     headers={"Accept": "application/json"}, **cuerpo)
    except httpx.HTTPError as exc:
        raise ImputacionIncierta(type(exc).__name__) from None
    if respuesta.status_code == 401 or respuesta.is_redirect:
        raise ImputacionRechazada("Tu sesión de CoopYa venció. Volvé a iniciar sesión.", 401)
    if respuesta.status_code == 403:
        raise ImputacionRechazada(f"Tu usuario no tiene permiso en CoopYa para {permiso}.", 403)
    return respuesta


def _leer(respuesta: httpx.Response, campo: str) -> tuple[bool, dict]:
    try:
        datos = respuesta.json()
        return datos[campo] is True, datos
    except (ValueError, KeyError, TypeError):
        raise ImputacionIncierta(f"HTTP {respuesta.status_code}") from None


def cargar_respuesta_icbc(token: str, lista: int, nombre: str, contenido: bytes) -> str:
    """Carga una lista completa con la sesión del usuario."""
    aplicada, datos = _leer(_enviar(
        "/Procesos/CargarRespuestaIcbc", "procesar presentaciones ICBC",
        data={"token": token, "nroArchivo": str(lista)}, files={"file": (nombre, contenido, "text/plain")},
    ), "success")
    mensaje = str(datos.get("message") or "")
    if not aplicada:
        raise ImputacionRechazada(mensaje or "CoopYa no aplicó la respuesta y no informó el motivo.")
    return mensaje


def registrar_cobro_manual(token: str, *, id_persona: int, id_cuota: int, haber: str,
                           importe_centavos: int, motivo: str) -> tuple[int, str]:
    """Registra un pago manual de cuota social en la cuenta corriente de la persona."""
    aplicado, datos = _leer(_enviar(
        "/Personas/RegistrarMovimientoManual", "ajustar cuentas corrientes",
        json={
            "idPersona": id_persona, "tipoMovimiento": "PAGO_MANUAL", "concepto": "CUOTA_SOCIAL",
            "importePesos": importe_centavos / 100, "periodoCubierto": f"{haber}-01",
            "productoCuota": "CS", "idCuota": id_cuota,
            "motivo": motivo, "medioDePago": "DEBITO ICBC", "token": token,
        },
    ), "ok")
    mensaje = str(datos.get("mensaje") or datos.get("error") or "")
    if not aplicado:
        # Un error interno puede ocurrir después de guardar: no se toma como rechazo.
        if datos.get("error"):
            raise ImputacionIncierta(mensaje)
        raise ImputacionRechazada(mensaje or "CoopYa no registró el cobro y no informó el motivo.")
    return int(datos.get("id") or 0), mensaje
