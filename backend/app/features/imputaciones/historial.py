"""Registro previo y posterior de cada imputación, para que nada quede sin rastro ni se repita."""

from dataclasses import dataclass, replace
import hashlib

from sqlalchemy import insert, select, true, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.features.imputaciones.icbc import NO_PROCESADO, Registro
from app.features.imputaciones.model import OperacionImputacion, RegistroImputacion, ahora


class YaImputado(RuntimeError):
    """El historial ya tiene alguno de los renglones, aplicado o en curso."""


@dataclass(frozen=True)
class Quien:
    id: int
    usuario: str
    ip: str | None


@dataclass(frozen=True)
class Archivo:
    nombre: str
    sha256: str


def clave(registro: Registro) -> str:
    """Identifica un renglón del banco aunque llegue otra vez en un archivo distinto.

    El que completamos nosotros lleva otra clave: si el banco lo responde después, es un hecho nuevo.
    """
    partes = (registro.vencimiento, registro.linea[35:39], registro.cbu, registro.importe_centavos,
              registro.referencia, registro.id_persona)
    if registro.resultado == NO_PROCESADO:
        partes += (NO_PROCESADO,)
    return hashlib.sha256("|".join(map(str, partes)).encode()).hexdigest()


def clave_completado(registro: Registro) -> str:
    """Clave con la que quedó anotado este renglón si lo completamos por falta de respuesta."""
    return clave(replace(registro, resultado=NO_PROCESADO))


def claves_vigentes(db: Session, claves: list[str]) -> set[str]:
    """Devuelve las claves que ya están imputadas o en curso en este entorno."""
    vigentes: set[str] = set()
    for i in range(0, len(claves), 1000):
        vigentes.update(db.scalars(select(RegistroImputacion.clave).where(
            RegistroImputacion.entorno == settings.COOPYA_DB_NAME,
            RegistroImputacion.vigente == true(),
            RegistroImputacion.clave.in_(claves[i:i + 1000]),
        )))
    return vigentes


def iniciar(db: Session, *, quien: Quien, archivo: Archivo, tipo: str, lista_banco: int, lista_coopya: int | None,
            detalle: str, original: bytes, enviado: bytes | None, registros: list[tuple[Registro, dict]]) -> int:
    """Guarda la operación antes de llamar a CoopYa. Si algo se corta, queda a la vista."""
    cobrados = [r for r, _ in registros if r.resultado == "OK"]
    operacion = OperacionImputacion(
        entorno=settings.COOPYA_DB_NAME, banco="ICBC", tipo=tipo, estado="EN_CURSO",
        lista_banco=lista_banco, lista_coopya=lista_coopya, registros=len(registros),
        cobrados=len(cobrados), cobrado_centavos=sum(r.importe_centavos for r in cobrados),
        detalle=detalle[:1000], archivo_nombre=archivo.nombre[-255:], archivo_sha256=archivo.sha256,
        original=original, enviado=enviado,
        usuario_id=quien.id, usuario=quien.usuario[:100], ip=(quien.ip or "")[:50] or None,
    )
    try:
        db.add(operacion)
        db.flush()
        db.execute(insert(RegistroImputacion), [{
            "operacion_id": operacion.id, "entorno": operacion.entorno, "clave": clave(r), "vigente": True,
            "referencia": r.referencia, "id_persona_banco": r.id_persona, "cbu": r.cbu,
            "vencimiento": r.vencimiento, "importe_centavos": r.importe_centavos, "resultado": r.resultado, **datos,
        } for r, datos in registros])
        db.commit()
    except IntegrityError:
        db.rollback()
        raise YaImputado("El historial ya tiene estos registros imputados o en curso. No se envió nada.") from None
    return operacion.id


def cerrar(db: Session, operacion_id: int, estado: str, respuesta: str, id_movimiento: int | None = None) -> None:
    """Anota cómo terminó. Sólo un rechazo confirmado libera los renglones para reintentar."""
    db.execute(update(OperacionImputacion).where(OperacionImputacion.id == operacion_id).values(
        estado=estado, respuesta=respuesta[:1000], fin=ahora()))
    cambios: dict = {}
    if estado == "RECHAZADA":
        cambios["vigente"] = False
    if id_movimiento:
        cambios["id_movimiento"] = id_movimiento
    if cambios:
        db.execute(update(RegistroImputacion).where(RegistroImputacion.operacion_id == operacion_id).values(**cambios))
    db.commit()
