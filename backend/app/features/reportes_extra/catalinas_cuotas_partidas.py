"""Deteccion de cuotas rendidas en partes para el Reporte 08 (sin dependencias de Oracle).

Huarpes puede rendir una cuota en varias filas, en el mismo mes o en meses distintos. Aca solo se
avisa: ningun aviso cambia el grupo de una fila ni lo que entra al CSV.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations
from typing import Literal, Optional, Protocol

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    CERO,
    EPSILON,
    CuotaMvOracle,
    _dec,
    _fmt_periodo,
    _fmt_pesos,
)

TipoAvisoPartes = Literal["COMPLETA_CUOTA", "RESTO_PENDIENTE", "DIFERENCIA_REPETIDA"]

# Diferencias menores son redondeo, no un resto por cobrar.
DIFERENCIA_MINIMA = Decimal("1.00")
# Con muchas filas por persona las sumas de tres coinciden por azar.
MAX_FILAS_PARA_TRES_PARTES = 80


class FilaControlada(Protocol):
    archivo: str
    fila_excel: int
    fecha: str
    dni: str
    importe: float
    grupo: str
    idprestamo: Optional[int]
    cuota_periodo: Optional[str]
    importe_cercano: Optional[float]
    haber_imputacion_csv: Optional[str]
    importe_imputacion_csv: Optional[float]


@dataclass(frozen=True)
class AvisoDetectado:
    tipo: TipoAvisoPartes
    texto: str
    idprestamo: int
    importe_cuota: Decimal
    # Identifica a las filas que juntas completan una misma cuota.
    numero_grupo: Optional[int] = None
    # Cuota impaga que el grupo podria cubrir y que ninguna otra fila tomo.
    cuota_disponible: Optional[str] = None
    falta: Decimal = CERO


@dataclass
class _DatosPersona:
    # importe de cuota -> prestamos que tienen cuotas por ese importe
    prestamos_por_importe: dict[Decimal, set[int]] = field(
        default_factory=lambda: defaultdict(set)
    )
    cuotas: list[CuotaMvOracle] = field(default_factory=list)


def _importe_referencia(fila: FilaControlada) -> Optional[Decimal]:
    """Importe de la cuota que la fila cubre, cuando ya se sabe cual es."""
    if fila.grupo == "IMPUTABLE" and fila.importe_imputacion_csv is not None:
        return _dec(fila.importe_imputacion_csv)
    if fila.grupo == "COBRADO" and fila.importe_cercano is not None:
        return _dec(fila.importe_cercano)
    return None


def _describir(fila: FilaControlada) -> str:
    return (
        f'fila {fila.fila_excel} de "{fila.archivo}" '
        f"({fila.fecha[:7]}, {_fmt_pesos(_dec(fila.importe))})"
    )


def _numero_mes(fila: FilaControlada) -> int:
    return int(fila.fecha[:4]) * 12 + int(fila.fecha[5:7])


def _puede_ser_parte(fila: FilaControlada, persona: _DatosPersona) -> bool:
    """Una parte es una fila sin resolver o con diferencia, que no equivale a una cuota entera."""
    importe = _dec(fila.importe)
    if importe in persona.prestamos_por_importe:
        return False
    if fila.grupo == "REVISAR":
        return True
    referencia = _importe_referencia(fila)
    return referencia is not None and abs(referencia - importe) >= DIFERENCIA_MINIMA


def _buscar_grupos(
    filas: list[FilaControlada], indices: list[int], importes_cuota: list[Decimal]
) -> list[tuple[tuple[int, ...], Decimal]]:
    """Elige grupos de 2 o 3 filas, sin repetir filas, que suman una cuota al centavo."""
    por_importe: dict[Decimal, list[int]] = defaultdict(list)
    for i in indices:
        por_importe[_dec(filas[i].importe)].append(i)

    candidatos: set[tuple[tuple[int, ...], Decimal]] = set()

    def completar(base: tuple[int, ...], cuota: Decimal) -> None:
        resto = cuota - sum((_dec(filas[i].importe) for i in base), CERO)
        if resto <= CERO:
            return
        for j in {
            j for d in (CERO, EPSILON, -EPSILON) for j in por_importe.get(resto + d, [])
        }:
            if j not in base:
                candidatos.add((tuple(sorted((*base, j))), cuota))

    for cuota in importes_cuota:
        for i in indices:
            completar((i,), cuota)
        if len(indices) <= MAX_FILAS_PARA_TRES_PARTES:
            for par in combinations(indices, 2):
                completar(par, cuota)

    def prioridad(candidato: tuple[tuple[int, ...], Decimal]) -> tuple:
        meses = [_numero_mes(filas[i]) for i in candidato[0]]
        return (len(meses), max(meses) - min(meses), min(meses), candidato)

    elegidos: list[tuple[tuple[int, ...], Decimal]] = []
    usadas: set[int] = set()
    for miembros, cuota in sorted(candidatos, key=prioridad):
        if usadas.isdisjoint(miembros):
            usadas.update(miembros)
            elegidos.append((miembros, cuota))
    return elegidos


def detectar_cuotas_partidas(
    filas: list[FilaControlada], cuotas: list[CuotaMvOracle]
) -> dict[int, AvisoDetectado]:
    """Devuelve el aviso de cada fila, por posicion en la lista."""
    personas: dict[str, _DatosPersona] = defaultdict(_DatosPersona)
    cuota_por_clave: dict[tuple[int, str], CuotaMvOracle] = {}
    for cuota in cuotas:
        importe = _dec(cuota.importe_cuota)
        if importe > DIFERENCIA_MINIMA:
            personas[cuota.dni].prestamos_por_importe[importe].add(cuota.idprestamo)
        personas[cuota.dni].cuotas.append(cuota)
        cuota_por_clave[(cuota.idprestamo, cuota.periodohaber)] = cuota

    asignadas = {
        (f.idprestamo, f.haber_imputacion_csv)
        for f in filas
        if f.grupo == "IMPUTABLE" and f.haber_imputacion_csv
    }
    avisos: dict[int, AvisoDetectado] = {}
    indices_por_dni: dict[str, list[int]] = defaultdict(list)
    for i, fila in enumerate(filas):
        if fila.dni in personas and _puede_ser_parte(fila, personas[fila.dni]):
            indices_por_dni[fila.dni].append(i)

    numero_grupo = 0
    for dni, indices in indices_por_dni.items():
        persona = personas[dni]
        for miembros, importe_cuota in _buscar_grupos(
            filas, indices, sorted(persona.prestamos_por_importe)
        ):
            numero_grupo += 1
            prestamos = persona.prestamos_por_importe[importe_cuota]
            impagas = [
                c
                for c in persona.cuotas
                if c.idprestamo in prestamos and _dec(c.saldocuota) == importe_cuota
            ]
            libres = sorted(
                (c for c in impagas if (c.idprestamo, c.periodohaber) not in asignadas),
                key=lambda c: c.periodohaber,
            )
            cubre = next(
                (
                    i
                    for i in miembros
                    if filas[i].grupo != "REVISAR" and filas[i].idprestamo in prestamos
                ),
                None,
            )
            if cubre is not None:
                idprestamo = filas[cubre].idprestamo
            elif libres:
                idprestamo = libres[0].idprestamo
            else:
                idprestamo = min(c.idprestamo for c in impagas) if impagas else min(prestamos)

            disponible = libres[0].periodohaber if cubre is None and libres else None
            todas_cobradas = all(filas[i].grupo == "COBRADO" for i in miembros)
            if cubre is None:
                if libres:
                    asignadas.add((libres[0].idprestamo, libres[0].periodohaber))
                    situacion = f"Tiene impaga la cuota {_fmt_periodo(libres[0].periodohaber)}."
                elif impagas:
                    situacion = "Sus cuotas impagas ya están tomadas por otras filas."
                else:
                    situacion = "No tiene cuotas impagas por ese importe."

            # Una parte puede estar resuelta contra otro prestamo de la misma persona.
            en_otro_prestamo = "".join(
                f" Atención: la {_describir(filas[i])} "
                f"{'figura cobrada en el' if filas[i].grupo == 'COBRADO' else 'va en el CSV al'} "
                f"préstamo #{filas[i].idprestamo}."
                for i in miembros
                if filas[i].grupo != "REVISAR" and filas[i].idprestamo not in prestamos
            )

            for i in miembros:
                otras = " y ".join(_describir(filas[j]) for j in miembros if j != i)
                texto = (
                    f"Junto con {otras} suma {_fmt_pesos(importe_cuota)}, "
                    f"una cuota del préstamo #{idprestamo}. "
                )
                if todas_cobradas:
                    texto += "Todas figuran cobradas."
                elif cubre is not None:
                    ya = (
                        "ya figura cobrada"
                        if filas[cubre].grupo == "COBRADO"
                        else "ya va completa en el CSV"
                    )
                    texto += (
                        f"Esa cuota {ya}; no imputar el resto aparte."
                        if i == cubre
                        else f"Esa cuota {ya} por la otra fila; no imputar esta aparte."
                    )
                else:
                    texto += situacion
                texto += en_otro_prestamo
                avisos[i] = AvisoDetectado(
                    tipo="COMPLETA_CUOTA",
                    texto=texto,
                    idprestamo=idprestamo,
                    importe_cuota=importe_cuota,
                    numero_grupo=numero_grupo,
                    cuota_disponible=disponible,
                )

    pendientes: dict[int, tuple[int, Decimal, Decimal, str]] = {}
    parciales_vistas: set[tuple[int, str]] = set()
    for i, fila in enumerate(filas):
        if i in avisos or fila.idprestamo is None or fila.grupo == "REVISAR":
            continue
        referencia = _importe_referencia(fila)
        if referencia is not None:
            falta = referencia - _dec(fila.importe)
            if falta >= DIFERENCIA_MINIMA:
                pendientes[i] = (
                    fila.idprestamo,
                    referencia,
                    falta,
                    f"Rindieron {_fmt_pesos(falta)} menos que la cuota de {_fmt_pesos(referencia)}.",
                )
            continue
        # Oracle aplico justo lo rendido, pero la cuota quedo con saldo.
        for periodo in (fila.cuota_periodo or "").split(" + "):
            clave = (fila.idprestamo, periodo.replace("-", ""))
            cuota = cuota_por_clave.get(clave)
            if fila.grupo != "COBRADO" or cuota is None or clave in asignadas | parciales_vistas:
                continue
            saldo = _dec(cuota.saldocuota)
            if DIFERENCIA_MINIMA <= saldo < _dec(cuota.importe_cuota):
                parciales_vistas.add(clave)
                pendientes[i] = (
                    fila.idprestamo,
                    _dec(cuota.importe_cuota),
                    saldo,
                    f"Cobrada en parte: a la cuota {periodo} le quedan {_fmt_pesos(saldo)} impagos.",
                )

    repeticiones = Counter((p, falta) for p, _, falta, _ in pendientes.values())
    for i, (idprestamo, importe_cuota, falta, texto) in pendientes.items():
        veces = repeticiones[(idprestamo, falta)]
        if veces >= 3:
            texto += (
                f" La misma diferencia se repite en {veces} filas de este préstamo: "
                "puede ser fija y no un resto por llegar."
            )
        else:
            texto += (
                " El resto no está en los Excel cargados; puede venir en una próxima rendición."
            )
        if filas[i].grupo == "IMPUTABLE":
            texto += " El CSV imputa la cuota completa."
        avisos[i] = AvisoDetectado(
            tipo="DIFERENCIA_REPETIDA" if veces >= 3 else "RESTO_PENDIENTE",
            texto=texto,
            idprestamo=idprestamo,
            importe_cuota=importe_cuota,
            falta=falta,
        )
    return avisos
