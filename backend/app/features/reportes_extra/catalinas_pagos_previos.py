"""Proteccion del Reporte 08 contra imputar dos veces la misma fila (sin dependencias de Oracle).

El calculo del Reporte 04 no reconoce un pago cargado con un haber bastante posterior al del Excel
cuando fue a una cuota vieja, ni cuando fue a una cuota futura. Son justo los pagos que genera el
CSV de imputacion: la fila volvia a figurar impaga y se le proponia otra cuota.
Aca se buscan los pagos que ninguna fila uso y que explican una fila todavia sin cobrar.
Coincidir en persona e importe no prueba que el pago sea de esa fila: puede ser de un Excel que no
se cargo. Por eso nunca se da por cobrada; queda para que una persona lo confirme o lo descarte.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Optional, Protocol

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    EPSILON,
    CobroDetalleOracle,
    LoteOracleInfo,
    _dec,
    _margen_tolerancia,
)

# Desde esta cantidad de registros es la rendicion mensual, no una imputacion por CSV.
REGISTROS_LOTE_MASIVO = 500


class FilaEvaluada(Protocol):
    fecha: str
    dni: str
    importe: float
    estado: str
    cobrado_en_otro_periodo: bool
    idcobro: Optional[int]
    idprestamo: Optional[int]
    cuota_periodo: Optional[str]
    haber_imputacion_csv: Optional[str]


@dataclass(frozen=True)
class PagoPrevio:
    pago: CobroDetalleOracle
    lote: LoteOracleInfo


def clave_contenido(fila: FilaEvaluada) -> tuple[str, str, Decimal]:
    """Identifica una fila aunque el Excel se haya renombrado."""
    return fila.dni, fila.fecha[:7], _dec(fila.importe)


def pagos_sin_usar(
    filas: list[FilaEvaluada], cobros: list[CobroDetalleOracle]
) -> list[CobroDetalleOracle]:
    """Pagos aplicados que ninguna fila cobrada consumio."""
    usados: Counter[tuple] = Counter()
    for f in filas:
        if f.estado == "COBRADO":
            periodos = [p.replace("-", "") for p in (f.cuota_periodo or "").split(" + ")]
            usados.update((f.idcobro, f.dni, f.idprestamo, p) for p in periodos)
    libres = []
    for c in cobros:
        if c.idprestador != 68 or c.idestadocobro != 2:
            continue
        clave = (c.idcobro, c.dni, c.idprestamo, c.periodohaber_cuota or "")
        if usados[clave] > 0:
            usados[clave] -= 1
        else:
            libres.append(c)
    return libres


def recibido_despues(lote: LoteOracleInfo, fecha_excel: str) -> bool:
    """Un pago recibido antes del mes del Excel no puede salir de esa fila."""
    return not lote.fecha_recepcion or lote.fecha_recepcion[:7] >= fecha_excel[:7]


def detectar_pagos_previos(
    filas: list[FilaEvaluada],
    libres: list[CobroDetalleOracle],
    lotes: dict[int, LoteOracleInfo],
    registros_por_lote: dict[int, int],
    tolerancia_pct: float,
    descartados: dict[tuple[str, str, Decimal], set[tuple[int, int]]],
) -> dict[int, PagoPrevio]:
    """Asigna 1 a 1 los pagos libres. Los quita de `libres` y devuelve el pago por posicion de fila."""
    encontrados: dict[int, PagoPrevio] = {}

    def es_masivo(c: CobroDetalleOracle) -> bool:
        return registros_por_lote.get(c.idcobro, 0) >= REGISTROS_LOTE_MASIVO

    def buscar(masivo: bool, tolerancia: float) -> None:
        for i, f in enumerate(filas):
            if i in encontrados or f.estado == "COBRADO":
                continue
            # Un pago mensual solo importa si la fila esta por salir en el CSV.
            if masivo and f.haber_imputacion_csv is None:
                continue
            importe = _dec(f.importe)
            margen = _margen_tolerancia(importe, tolerancia) if tolerancia else EPSILON
            candidatos = [
                c
                for c in libres
                if c.dni == f.dni
                and (c.idcobro, c.idcobroreg) not in descartados.get(clave_contenido(f), ())
                and es_masivo(c) == masivo
                and abs(c.importe - importe) <= margen
                and recibido_despues(lotes[c.idcobro], f.fecha)
                # La cuota del mismo mes de la rendicion es el cobro normal de ese mes.
                and not (masivo and c.periodohaber_cuota == lotes[c.idcobro].periodo_haber)
            ]
            if not candidatos:
                continue

            def prioridad(c: CobroDetalleOracle) -> tuple[Decimal, str, str, int, int]:
                lote = lotes[c.idcobro]
                return (
                    abs(c.importe - importe),
                    lote.fecha_recepcion,
                    c.periodohaber_cuota or "",
                    c.idcobro,
                    c.idcobroreg,
                )

            pago = min(candidatos, key=prioridad)
            libres.remove(pago)
            encontrados[i] = PagoPrevio(pago, lotes[pago.idcobro])

    for masivo in (False, True):
        buscar(masivo, 0.0)
        if tolerancia_pct > 0:
            buscar(masivo, tolerancia_pct)
    return encontrados


def pagos_de_otro_haber(
    filas: list[FilaEvaluada],
    cobros: list[CobroDetalleOracle],
    lotes: dict[int, LoteOracleInfo],
) -> dict[int, PagoPrevio]:
    """Pago de cada fila que el 04 da por cobrada con un lote de otro haber."""
    encontrados: dict[int, PagoPrevio] = {}
    tomados: set[tuple[int, int]] = set()
    for i, f in enumerate(filas):
        if f.estado != "COBRADO" or not f.cobrado_en_otro_periodo or not f.cuota_periodo:
            continue
        if " + " in f.cuota_periodo:
            continue
        cuota = f.cuota_periodo.replace("-", "")
        pago = next(
            (
                c
                for c in cobros
                if (c.idcobro, c.dni, c.idprestamo, c.periodohaber_cuota)
                == (f.idcobro, f.dni, f.idprestamo, cuota)
                and c.idprestador == 68
                and c.idestadocobro == 2
                and (c.idcobro, c.idcobroreg) not in tomados
            ),
            None,
        )
        if pago is not None:
            tomados.add((pago.idcobro, pago.idcobroreg))
            encontrados[i] = PagoPrevio(pago, lotes[pago.idcobro])
    return encontrados
