"""API del historial de imputaciones. Se consulta, se exporta y se verifica; no se edita ni se borra."""

import csv
from datetime import date, datetime, time, timedelta
from io import StringIO
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, field_serializer
import pyodbc
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.controller import obtener_perfil_verificado
from app.features.imputaciones import historial, repository
from app.features.imputaciones.model import OperacionImputacion as Operacion, RegistroImputacion, ahora

router = APIRouter(
    prefix="/imputaciones/historial", tags=["Imputación"], dependencies=[Depends(obtener_perfil_verificado)],
)
logger = logging.getLogger(__name__)
POR_PAGINA = 50
ESPERA = timedelta(minutes=5)

Tipo = Literal["LISTA", "LISTA_INCOMPLETA", "LISTA_COMPLETADA", "COBRO_MANUAL"]
Estado = Literal["EN_CURSO", "APLICADA", "RECHAZADA", "INCIERTA"]


class OperacionResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    entorno: str
    banco: str
    tipo: str
    estado: str
    lista_banco: int
    lista_coopya: int | None
    registros: int
    cobrados: int
    cobrado_centavos: int
    detalle: str
    archivo_nombre: str
    archivo_sha256: str
    usuario: str
    respuesta: str | None
    inicio: datetime
    fin: datetime | None

    @field_serializer("inicio", "fin")
    def _utc(self, valor: datetime | None) -> str | None:
        return f"{valor.isoformat()}Z" if valor else None


class RegistroResumen(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    referencia: str
    id_persona_banco: int
    id_persona: int | None
    cbu: str
    vencimiento: str
    importe_centavos: int
    resultado: str
    identificado_por: str | None
    id_cuota: int | None
    haber: str | None
    id_movimiento: int | None
    repetido_con: str | None


class Pagina(BaseModel):
    total: int
    pagina: int
    por_pagina: int
    operaciones: list[OperacionResumen]


class OperacionDetalle(OperacionResumen):
    movimientos: list[RegistroResumen]


def _filtrar(consulta, desde: date | None, hasta: date | None, tipo: Tipo | None, estado: Estado | None,
             buscar: int | None, repetidos: bool):
    """Aplica los mismos filtros a la pantalla y a la exportación. Las fechas son de Argentina (UTC-3)."""
    if desde:
        consulta = consulta.where(Operacion.inicio >= datetime.combine(desde, time(3)))
    if hasta:
        consulta = consulta.where(Operacion.inicio < datetime.combine(hasta + timedelta(days=1), time(3)))
    if tipo:
        consulta = consulta.where(Operacion.tipo == tipo)
    if estado:
        consulta = consulta.where(Operacion.estado == estado)
    if buscar is not None:
        consulta = consulta.where(
            (Operacion.lista_banco == buscar) | (Operacion.lista_coopya == buscar)
            | Operacion.movimientos.any(RegistroImputacion.id_persona == buscar))
    if repetidos:
        consulta = consulta.where(Operacion.movimientos.any(RegistroImputacion.repetido_con.is_not(None)))
    return consulta


def _buscar(db: Session, operacion_id: int) -> Operacion:
    operacion = db.get(Operacion, operacion_id)
    if operacion is None:
        raise HTTPException(404, "La operación no existe.")
    return operacion


@router.get("", response_model=Pagina)
def listar(desde: date | None = None, hasta: date | None = None, tipo: Tipo | None = None,
           estado: Estado | None = None, buscar: Annotated[int | None, Query(ge=0, le=2147483647)] = None,
           repetidos: bool = False, pagina: Annotated[int, Query(ge=1)] = 1, db: Session = Depends(get_db)):
    """Lista las operaciones, de la más nueva a la más vieja. `buscar` es una lista o una persona."""
    filtros = (desde, hasta, tipo, estado, buscar, repetidos)
    total = db.scalar(_filtrar(select(func.count(Operacion.id)), *filtros))
    operaciones = db.scalars(_filtrar(select(Operacion), *filtros).order_by(Operacion.id.desc())
                             .offset((pagina - 1) * POR_PAGINA).limit(POR_PAGINA)).all()
    return Pagina(total=total, pagina=pagina, por_pagina=POR_PAGINA, operaciones=operaciones)


@router.get("/exportar")
def exportar(desde: date | None = None, hasta: date | None = None, tipo: Tipo | None = None,
             estado: Estado | None = None, buscar: Annotated[int | None, Query(ge=0, le=2147483647)] = None,
             repetidos: bool = False, db: Session = Depends(get_db)):
    """Descarga los renglones del historial para revisarlos en Excel."""
    elegidas = _filtrar(select(Operacion.id), desde, hasta, tipo, estado, buscar, repetidos)
    consulta = (select(Operacion, RegistroImputacion).join(RegistroImputacion.operacion)
                .where(Operacion.id.in_(elegidas)))
    if repetidos:
        consulta = consulta.where(RegistroImputacion.repetido_con.is_not(None))
    salida = StringIO()
    escritor = csv.writer(salida, delimiter=";")
    escritor.writerow(["Operación", "Fecha", "Usuario", "Sistema", "Tipo", "Estado", "Lista del banco", "Lista CoopYa",
                       "Referencia", "Persona", "CBU", "Vencimiento", "Importe", "Resultado", "Haber", "Movimiento",
                       "Identificada por", "También cobrado en", "Archivo", "Detalle", "Respuesta de CoopYa"])
    for o, r in db.execute(consulta.order_by(Operacion.id, RegistroImputacion.id)):
        escritor.writerow([_celda(v) for v in (
            o.id, (o.inicio - timedelta(hours=3)).strftime("%d/%m/%Y %H:%M"), o.usuario, o.entorno, o.tipo, o.estado,
            o.lista_banco, o.lista_coopya, r.referencia, r.id_persona, f"'{r.cbu}",
            f"{r.vencimiento[6:]}/{r.vencimiento[4:6]}/{r.vencimiento[:4]}",
            f"{r.importe_centavos / 100:.2f}".replace(".", ","), r.resultado, r.haber, r.id_movimiento,
            r.identificado_por, r.repetido_con, o.archivo_nombre, o.detalle, o.respuesta)])
    return Response(salida.getvalue().encode("utf-8-sig"), media_type="text/csv", headers={
        "Content-Disposition": 'attachment; filename="HISTORIAL_IMPUTACIONES.csv"', "Cache-Control": "no-store"})


def _celda(valor) -> str:
    """Evita que Excel ejecute como fórmula un texto que vino de afuera."""
    texto = "" if valor is None else str(valor)
    return f"'{texto}" if texto[:1] in "=+-@\t\r" and texto else texto


@router.get("/{operacion_id}", response_model=OperacionDetalle)
def detalle(operacion_id: int, db: Session = Depends(get_db)):
    """Muestra una operación con todos sus renglones."""
    return _buscar(db, operacion_id)


@router.get("/{operacion_id}/archivo")
def archivo(operacion_id: int, version: Literal["original", "enviado"], db: Session = Depends(get_db)):
    """Descarga lo que mandó el banco o lo que se cargó en CoopYa."""
    operacion = _buscar(db, operacion_id)
    contenido = getattr(operacion, version)
    if contenido is None:
        raise HTTPException(404, "Esta operación no cargó un archivo en CoopYa.")
    lista = operacion.lista_banco if version == "original" else operacion.lista_coopya
    return Response(contenido, media_type="text/plain", headers={
        "Content-Disposition": f'attachment; filename="OPERACION_{operacion.id}_{version.upper()}_{lista}.txt"',
        "Cache-Control": "no-store"})


@router.post("/{operacion_id}/verificar", response_model=OperacionResumen)
def verificar(operacion_id: int, db: Session = Depends(get_db)):
    """Consulta en CoopYa cómo terminó una operación que no quedó confirmada. No imputa nada."""
    operacion = _buscar(db, operacion_id)
    if operacion.estado not in ("EN_CURSO", "INCIERTA"):
        return operacion
    if operacion.entorno != historial.settings.COOPYA_DB_NAME:
        raise HTTPException(409, f"Esta operación es de {operacion.entorno} y el sistema trabaja con otra base.")
    if ahora() - operacion.inicio < ESPERA:
        raise HTTPException(409, "La operación es reciente y puede estar en curso. Probá en unos minutos.")
    try:
        estado, mensaje, movimiento = _consultar(operacion)
    except (pyodbc.Error, RuntimeError):
        logger.exception("No se pudo verificar la operación %s", operacion_id)
        raise HTTPException(503, "No se pudo consultar CoopYa. Probá de nuevo.") from None
    historial.cerrar(db, operacion_id, estado, f"{operacion.respuesta or ''} Verificación: {mensaje}".strip(), movimiento)
    db.refresh(operacion)
    return operacion


def _consultar(operacion: Operacion) -> tuple[str, str, int | None]:
    if operacion.tipo != "COBRO_MANUAL":
        carga = repository.obtener_carga(operacion.lista_coopya)
        if carga.respuestas == carga.imputados >= operacion.registros:
            return "APLICADA", "la lista quedó cargada e imputada.", None
        if not carga.respuestas:
            return "RECHAZADA", "CoopYa no tiene la respuesta; se puede volver a imputar.", None
        return "INCIERTA", "la lista está cargada con diferencias. Revisala en CoopYa.", None
    registro = operacion.movimientos[0]
    cobro = repository.buscar_cobro_manual(registro.id_persona, f"[SF-{registro.clave[:16]}]")
    if cobro is None:
        return "RECHAZADA", "CoopYa no tiene el cobro; se puede volver a imputar.", None
    if repository.estado_cuota(registro.id_cuota) == "PAGADA":
        return "APLICADA", "el cobro está registrado y la cuota figura pagada.", cobro.id_movimiento
    return "INCIERTA", "el cobro está registrado, pero la cuota no figura pagada.", cobro.id_movimiento
