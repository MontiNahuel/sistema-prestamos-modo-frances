"""Alta, reemplazo y baja de los Excel de Huarpes guardados."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.features.imputaciones.model import ahora
from app.features.reportes_extra.catalinas_imputaciones_historial import centavos
from app.features.reportes_extra.catalinas_rendiciones_model import (
    CatalinasRendicion,
    CatalinasRendicionFila,
)
from app.features.reportes_extra.catalinas_schemas import CatalinasExcelFilaInput


class ExcelAGuardar(BaseModel):
    archivo: str = Field(..., min_length=1, max_length=200)
    filas: list[CatalinasExcelFilaInput] = Field(..., min_length=1, max_length=20000)
    # Que hacer si el mes ya tiene otro Excel. Sin definir, no se guarda y se pregunta.
    si_existe: Optional[Literal["REEMPLAZAR", "SUMAR"]] = None


class GuardarRendicionesRequest(BaseModel):
    archivos: list[ExcelAGuardar] = Field(..., min_length=1, max_length=60)


class ResultadoGuardado(BaseModel):
    archivo: str
    periodo: str
    resultado: Literal["GUARDADO", "REPETIDO", "A_DEFINIR"]
    # Excel que ya estaban cargados para ese mes, o el que es igual a este.
    existentes: list[str] = []


class RendicionResumen(BaseModel):
    id: int
    archivo: str
    periodo: str
    cantidad_filas: int
    importe: float
    usuario: str
    creado_en: datetime


@dataclass(frozen=True)
class FilaRendida:
    """Con los mismos campos que usa el historial para ubicar una fila."""

    archivo: str
    fila_excel: int
    fecha: str
    dni: str
    nombre: Optional[str]
    importe: float


def _huella(filas: list[CatalinasExcelFilaInput]) -> str:
    contenido = sorted(f"{f.fecha}|{f.dni}|{centavos(f.importe)}" for f in filas)
    return hashlib.sha256("\n".join(contenido).encode()).hexdigest()


def _vigentes(db: Session) -> list[CatalinasRendicion]:
    return list(
        db.scalars(
            select(CatalinasRendicion)
            .where(CatalinasRendicion.vigente == true())
            .order_by(CatalinasRendicion.periodo, CatalinasRendicion.orden)
        )
    )


def _dar_de_baja(rendicion: CatalinasRendicion, usuario: str) -> None:
    rendicion.vigente, rendicion.anulado_por, rendicion.anulado_en = False, usuario, ahora()


def guardar(db: Session, req: GuardarRendicionesRequest, usuario: str) -> list[ResultadoGuardado]:
    resultados: list[ResultadoGuardado] = []
    vigentes = _vigentes(db)
    try:
        for excel in req.archivos:
            huella = _huella(excel.filas)
            periodo = Counter(f.fecha[:7] for f in excel.filas).most_common(1)[0][0]
            iguales = [r.archivo for r in vigentes if r.huella == huella]
            del_mes = [r for r in vigentes if r.periodo == periodo]
            if iguales or (del_mes and excel.si_existe is None):
                resultados.append(
                    ResultadoGuardado(
                        archivo=excel.archivo,
                        periodo=periodo,
                        resultado="REPETIDO" if iguales else "A_DEFINIR",
                        existentes=iguales or [r.archivo for r in del_mes],
                    )
                )
                continue
            if excel.si_existe == "REEMPLAZAR":
                for r in del_mes:
                    _dar_de_baja(r, usuario)
                    vigentes.remove(r)
                del_mes = []
                db.flush()
            nueva = CatalinasRendicion(
                archivo=excel.archivo,
                periodo=periodo,
                orden=max((r.orden for r in del_mes), default=-1) + 1,
                huella=huella,
                cantidad_filas=len(excel.filas),
                importe_centavos=sum(centavos(f.importe) for f in excel.filas),
                usuario=usuario,
                filas=[
                    CatalinasRendicionFila(
                        fila_excel=f.fila_excel,
                        fecha=f.fecha,
                        dni=f.dni,
                        nombre=f.nombre,
                        importe_centavos=centavos(f.importe),
                    )
                    for f in excel.filas
                ],
            )
            db.add(nueva)
            db.flush()
            vigentes.append(nueva)
            resultados.append(
                ResultadoGuardado(archivo=excel.archivo, periodo=periodo, resultado="GUARDADO")
            )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Otra persona cargó un Excel del mismo mes recién. No se guardó nada: actualizá la lista.",
        ) from exc
    return resultados


def listar(db: Session) -> list[RendicionResumen]:
    return [
        RendicionResumen(
            id=r.id,
            archivo=r.archivo,
            periodo=r.periodo,
            cantidad_filas=r.cantidad_filas,
            importe=r.importe_centavos / 100,
            usuario=r.usuario,
            creado_en=r.creado_en,
        )
        for r in _vigentes(db)
    ]


def quitar(db: Session, rendicion_id: int, usuario: str) -> None:
    rendicion = db.get(CatalinasRendicion, rendicion_id)
    if rendicion is None or not rendicion.vigente:
        raise HTTPException(status_code=404, detail="Ese Excel ya no está cargado.")
    _dar_de_baja(rendicion, usuario)
    db.commit()


def filas_vigentes(db: Session) -> list[FilaRendida]:
    filas = db.execute(
        select(CatalinasRendicion.archivo, CatalinasRendicionFila)
        .join(CatalinasRendicionFila.rendicion)
        .where(CatalinasRendicion.vigente == true())
        .order_by(CatalinasRendicionFila.fecha, CatalinasRendicionFila.id)
    )
    return [
        FilaRendida(archivo, f.fila_excel, f.fecha, f.dni, f.nombre, f.importe_centavos / 100)
        for archivo, f in filas
    ]
