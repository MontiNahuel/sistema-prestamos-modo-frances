"""Registro y consulta del historial de imputaciones de Catalinas (base propia, no Oracle)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Literal, Optional, Protocol

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.features.imputaciones.model import ahora
from app.features.reportes_extra.catalinas_imputaciones_model import CatalinasImputacion

OrigenImputacion = Literal["CSV", "CONFIRMADA", "DESCARTADA"]
# SQL Server admite hasta 2100 parametros por consulta.
MAX_DNIS_POR_CONSULTA = 1000


class FilaImputacion(BaseModel):
    archivo: str = Field(..., min_length=1, max_length=200)
    fila_excel: int = Field(..., ge=1)
    fecha: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    dni: str = Field(..., min_length=1, max_length=20)
    importe: Decimal = Field(..., gt=0)
    idprestamo: int
    haber_cuota: Optional[str] = Field(default=None, pattern=r"^\d{6}$")
    importe_imputado: Decimal = Field(..., gt=0)
    idcobro: Optional[int] = None
    idcobroreg: Optional[int] = None


class RegistrarImputacionesRequest(BaseModel):
    origen: OrigenImputacion
    filas: list[FilaImputacion] = Field(..., min_length=1, max_length=5000)

    @model_validator(mode="after")
    def validar_datos_por_origen(self) -> "RegistrarImputacionesRequest":
        for f in self.filas:
            if self.origen == "CSV" and f.haber_cuota is None:
                raise ValueError("Falta la cuota de una fila del CSV.")
            if self.origen != "CSV" and (f.idcobro is None or f.idcobroreg is None):
                raise ValueError("Falta el pago de Oracle de una fila.")
        return self


class RegistrarImputacionesResponse(BaseModel):
    operacion: str
    registradas: int


class FilaExcel(Protocol):
    archivo: str
    fila_excel: int
    fecha: str
    dni: str
    importe: float


def centavos(importe: float | Decimal) -> int:
    return int((Decimal(str(importe)) * 100).to_integral_value())


def cargar_vigentes(db: Session, dnis: list[str]) -> list[CatalinasImputacion]:
    resultado: list[CatalinasImputacion] = []
    for i in range(0, len(dnis), MAX_DNIS_POR_CONSULTA):
        resultado.extend(
            db.scalars(
                select(CatalinasImputacion)
                .where(
                    CatalinasImputacion.vigente == true(),
                    CatalinasImputacion.dni.in_(dnis[i : i + MAX_DNIS_POR_CONSULTA]),
                )
                .order_by(CatalinasImputacion.id)
            )
        )
    return resultado


def ubicar_en_filas(
    filas: list[FilaExcel], registros: list[CatalinasImputacion]
) -> dict[int, CatalinasImputacion]:
    """Asigna cada registro a una fila. Si el Excel se renombro, vale persona, mes e importe."""

    def clave(f: FilaExcel | CatalinasImputacion, importe: int) -> tuple[str, str, int]:
        return f.dni, f.fecha[:7], importe

    pendientes: dict[tuple[str, str, int], list[CatalinasImputacion]] = defaultdict(list)
    for r in registros:
        pendientes[clave(r, r.importe_centavos)].append(r)
    ubicados: dict[int, CatalinasImputacion] = {}
    for exacta in (True, False):
        for i, f in enumerate(filas):
            if i in ubicados:
                continue
            lista = pendientes.get(clave(f, centavos(f.importe)), [])
            r = next(
                (
                    r
                    for r in lista
                    if not exacta or (r.archivo, r.fila_excel) == (f.archivo, f.fila_excel)
                ),
                None,
            )
            if r is not None:
                lista.remove(r)
                ubicados[i] = r
    return ubicados


def registrar(
    db: Session, req: RegistrarImputacionesRequest, usuario: str
) -> RegistrarImputacionesResponse:
    """Guarda todo o nada. Si algo ya estaba registrado no se guarda y el CSV no se debe descargar."""
    operacion = str(uuid.uuid4())
    db.add_all(
        CatalinasImputacion(
            # Un CSV se anula entero. Las decisiones a mano, de a una.
            operacion=operacion if req.origen == "CSV" else str(uuid.uuid4()),
            origen=req.origen,
            archivo=f.archivo,
            fila_excel=f.fila_excel,
            fecha=f.fecha,
            dni=f.dni,
            importe_centavos=centavos(f.importe),
            idprestamo=f.idprestamo,
            haber_cuota=f.haber_cuota,
            importe_imputado_centavos=centavos(f.importe_imputado),
            idcobro=f.idcobro,
            idcobroreg=f.idcobroreg,
            usuario=usuario,
        )
        for f in req.filas
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=(
                "Alguna de estas filas, cuotas o pagos ya está registrada en el historial. "
                "No se guardó nada: volvé a controlar los Excel para ver lo actualizado."
            ),
        ) from exc
    return RegistrarImputacionesResponse(operacion=operacion, registradas=len(req.filas))


def anular(db: Session, operacion: str, usuario: str) -> int:
    """Deja sin efecto una operacion completa, por ejemplo un CSV que no se llego a cargar."""
    registros = list(
        db.scalars(
            select(CatalinasImputacion).where(
                CatalinasImputacion.operacion == operacion, CatalinasImputacion.vigente == true()
            )
        )
    )
    if not registros:
        raise HTTPException(status_code=404, detail="Esa operación no existe o ya fue anulada.")
    momento = ahora()
    for r in registros:
        r.vigente, r.anulado_por, r.anulado_en = False, usuario, momento
    db.commit()
    return len(registros)
