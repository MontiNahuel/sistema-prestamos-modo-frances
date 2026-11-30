"""Motor puro de conciliacion e imputacion virtual (simulador) para Excel Catalinas vs Oracle.

Este modulo no tiene dependencias de Oracle ni FastAPI: recibe estructuras
inmutables ya cargadas y ejecuta el cruce 1 a 1 contra cobrodetalle y la
simulacion cronologica determinista FIFO sobre cuotas impagas reales.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from app.features.reportes_extra.catalinas_schemas import (
    CatalinasConciliacionFilaResult,
    CatalinasConciliacionResumen,
    CatalinasExcelFilaInput,
    CatalinasLoteDetectado,
    CatalinasPrestamoReconstruido,
    CategoriaConciliacion,
)

CERO = Decimal("0.00")
EPSILON = Decimal("0.01")


def _dec(valor: float | int | Decimal) -> Decimal:
    return Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _fmt_pesos(valor: Decimal) -> str:
    """Formatea un Decimal al estilo pesos argentinos ($12.345,67)."""
    texto = f"{abs(valor):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"-${texto}" if valor < CERO else f"${texto}"


def _fmt_periodo(periodo: str) -> str:
    limpio = periodo.strip()
    return f"{limpio[:4]}-{limpio[4:6]}" if len(limpio) == 6 else limpio


def _fmt_lista_periodos(periodos: list[str]) -> str:
    formateados = [_fmt_periodo(p) for p in periodos]
    if len(formateados) <= 1:
        return "".join(formateados)
    return ", ".join(formateados[:-1]) + f" y {formateados[-1]}"


@dataclass(frozen=True)
class LoteOracleInfo:
    idcobro: int
    periodo_haber: str
    fecha_recepcion: str


@dataclass(frozen=True)
class CobroDetalleOracle:
    idcobro: int
    idcobroreg: int
    dni: str
    idprestador: int
    idprestamo: Optional[int]
    idestadocobro: int
    importe: Decimal
    periodohaber_cuota: Optional[str]
    detalle_error: Optional[str]


@dataclass(frozen=True)
class CuotaMvOracle:
    dni: str
    nombre_persona: Optional[str]
    idprestamo: int
    estado_prestamo: str
    importe_cuota: Decimal
    idcuota: int
    periodohaber: str
    saldocuota: Decimal


@dataclass
class _CuotaVirtual:
    idcuota: int
    periodohaber: str
    saldo_restante: Decimal


@dataclass
class _PrestamoVirtual:
    dni: str
    nombre_persona: Optional[str]
    idprestamo: int
    estado_prestamo: str
    importe_cuota: Decimal
    saldo_inicial_mv: Decimal
    cuotas_impagas_inicial: int
    cuotas_pendientes: list[_CuotaVirtual] = field(default_factory=list)
    filas_imputadas_oracle: int = 0
    importe_imputado_oracle: Decimal = CERO
    filas_simuladas: int = 0
    importe_simulado: Decimal = CERO
    filas_sobrante: int = 0
    importe_sobrante: Decimal = CERO

    @property
    def saldo_actual(self) -> Decimal:
        return sum((c.saldo_restante for c in self.cuotas_pendientes), CERO)

    @property
    def cuotas_impagas_actuales(self) -> int:
        return sum(1 for c in self.cuotas_pendientes if c.saldo_restante > EPSILON)


def resolver_lotes_por_fecha(
    fechas_excel: list[str],
    lotes_oracle: list[LoteOracleInfo],
    margen_dias: int,
) -> tuple[dict[str, list[LoteOracleInfo]], list[CatalinasLoteDetectado]]:
    """Asocia cada fecha del Excel con TODOS los lotes Oracle de ese periodo_haber (YYYYMM)."""
    fechas_unicas = sorted(set(fechas_excel))
    lotes_por_periodo: dict[str, list[LoteOracleInfo]] = defaultdict(list)
    for lote in lotes_oracle:
        if lote.periodo_haber:
            lotes_por_periodo[lote.periodo_haber].append(lote)

    mapa: dict[str, list[LoteOracleInfo]] = {}
    detectados: list[CatalinasLoteDetectado] = []

    for fecha_str in fechas_unicas:
        periodo = fecha_str.replace("-", "")[:6]
        coincidencias = sorted(lotes_por_periodo.get(periodo, []), key=lambda item: item.idcobro)

        if not coincidencias:
            fecha_dt = date.fromisoformat(fecha_str)
            cercanos = [
                (abs((date.fromisoformat(lote.fecha_recepcion) - fecha_dt).days), lote)
                for lote in lotes_oracle
                if lote.fecha_recepcion
                and abs((date.fromisoformat(lote.fecha_recepcion) - fecha_dt).days) <= margen_dias
            ]
            if cercanos:
                min_diff = min(d for d, _ in cercanos)
                coincidencias = sorted(
                    [lote for d, lote in cercanos if d == min_diff],
                    key=lambda item: item.idcobro,
                )

        mapa[fecha_str] = coincidencias
        if not coincidencias:
            detectados.append(CatalinasLoteDetectado(fecha_excel=fecha_str, periodo_haber=periodo))
        else:
            for lote in coincidencias:
                diff = (
                    abs((date.fromisoformat(lote.fecha_recepcion) - date.fromisoformat(fecha_str)).days)
                    if lote.fecha_recepcion
                    else None
                )
                detectados.append(
                    CatalinasLoteDetectado(
                        fecha_excel=fecha_str,
                        idcobro=lote.idcobro,
                        periodo_haber=lote.periodo_haber,
                        fecha_recepcion=lote.fecha_recepcion,
                        diferencia_dias=diff,
                    )
                )

    return mapa, detectados


def _construir_prestamos_virtuales(
    cuotas_mv: list[CuotaMvOracle],
) -> tuple[dict[int, _PrestamoVirtual], dict[str, list[_PrestamoVirtual]]]:
    por_prestamo: dict[int, list[CuotaMvOracle]] = defaultdict(list)
    for cuota in cuotas_mv:
        por_prestamo[cuota.idprestamo].append(cuota)

    prestamos_by_id: dict[int, _PrestamoVirtual] = {}
    prestamos_by_dni: dict[str, list[_PrestamoVirtual]] = defaultdict(list)

    for idprestamo, lista in sorted(por_prestamo.items()):
        ordenada = sorted(lista, key=lambda c: (c.periodohaber, c.idcuota))
        primera = ordenada[0]
        pendientes = [
            _CuotaVirtual(idcuota=c.idcuota, periodohaber=c.periodohaber, saldo_restante=c.saldocuota)
            for c in ordenada
            if c.saldocuota > EPSILON
        ]
        saldo_inicial = sum((c.saldo_restante for c in pendientes), CERO)
        pv = _PrestamoVirtual(
            dni=primera.dni,
            nombre_persona=primera.nombre_persona,
            idprestamo=idprestamo,
            estado_prestamo=primera.estado_prestamo,
            importe_cuota=primera.importe_cuota,
            saldo_inicial_mv=saldo_inicial,
            cuotas_impagas_inicial=len(pendientes),
            cuotas_pendientes=pendientes,
        )
        prestamos_by_id[idprestamo] = pv
        prestamos_by_dni[primera.dni].append(pv)

    return prestamos_by_id, prestamos_by_dni


def _consumir_aplicado(
    pool_aplicados: list[CobroDetalleOracle],
    importe: Decimal,
    *,
    tolerancia_pct: float = 0.0,
) -> list[CobroDetalleOracle]:
    """Consume 1 a 1 un cobro aplicado exacto, agrupado (2-3 cuotas) o dentro de tolerancia."""
    for idx, mov in enumerate(pool_aplicados):
        if abs(mov.importe - importe) <= EPSILON:
            return [pool_aplicados.pop(idx)]

    por_prestamo: dict[Optional[int], list[int]] = defaultdict(list)
    for idx, mov in enumerate(pool_aplicados):
        por_prestamo[mov.idprestamo].append(idx)

    for indices in por_prestamo.values():
        if len(indices) < 2:
            continue
        for i in range(len(indices)):
            for j in range(i + 1, len(indices)):
                idx_a, idx_b = indices[i], indices[j]
                if abs(pool_aplicados[idx_a].importe + pool_aplicados[idx_b].importe - importe) <= EPSILON:
                    b = pool_aplicados.pop(idx_b)
                    a = pool_aplicados.pop(idx_a)
                    return [a, b]
                for k in range(j + 1, len(indices)):
                    idx_c = indices[k]
                    suma = (
                        pool_aplicados[idx_a].importe
                        + pool_aplicados[idx_b].importe
                        + pool_aplicados[idx_c].importe
                    )
                    if abs(suma - importe) <= EPSILON:
                        c = pool_aplicados.pop(idx_c)
                        b = pool_aplicados.pop(idx_b)
                        a = pool_aplicados.pop(idx_a)
                        return [a, b, c]

    if tolerancia_pct > 0 and pool_aplicados:
        margen = _margen_tolerancia(importe, tolerancia_pct)
        candidatos = [
            (abs(mov.importe - importe), idx)
            for idx, mov in enumerate(pool_aplicados)
            if abs(mov.importe - importe) <= margen
        ]
        if candidatos:
            candidatos.sort(key=lambda item: item[0])
            return [pool_aplicados.pop(candidatos[0][1])]
    return []


def _consumir_no_aplicado(
    pool: list[CobroDetalleOracle],
    importe: Decimal,
    *,
    tolerancia_pct: float = 0.0,
) -> Optional[CobroDetalleOracle]:
    for idx, mov in enumerate(pool):
        if abs(mov.importe - importe) <= EPSILON:
            return pool.pop(idx)
    if tolerancia_pct > 0 and pool:
        margen = _margen_tolerancia(importe, tolerancia_pct)
        candidatos = [
            (abs(mov.importe - importe), idx)
            for idx, mov in enumerate(pool)
            if abs(mov.importe - importe) <= margen
        ]
        if candidatos:
            candidatos.sort(key=lambda item: item[0])
            return pool.pop(candidatos[0][1])
    return None


def _descripcion_estado_cobro(mov: Optional[CobroDetalleOracle], lote: Optional[LoteOracleInfo]) -> str:
    if lote is None:
        return "SIN LOTE ORACLE PARA ESE PERÍODO"
    if mov is None:
        return "NO INGRESADO EN LOTE"
    if mov.idestadocobro == 2:
        return "APLICADO"
    if mov.idestadocobro == 1:
        return "SIN APLICAR"
    if mov.idprestador == -1:
        return f"ERROR -1: {mov.detalle_error}" if mov.detalle_error else "ERROR -1"
    detalle = mov.detalle_error or "ERROR"
    return f"ERROR 68: {detalle}"


def _margen_tolerancia(cuota: Decimal, tolerancia_pct: float) -> Decimal:
    if tolerancia_pct <= 0:
        return EPSILON
    margen = (cuota * Decimal(str(tolerancia_pct))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return max(margen, Decimal("100.00"))


def _mejor_multiplicador_cuota(importe: Decimal, cuota: Decimal) -> tuple[int, Decimal]:
    if cuota <= CERO:
        return 1, abs(importe)
    mejor_k = 1
    mejor_diff = abs(importe - cuota)
    for k in range(2, 7):
        diff = abs(importe - cuota * k)
        if diff < mejor_diff:
            mejor_k = k
            mejor_diff = diff
    return mejor_k, mejor_diff


def _seleccionar_prestamo_objetivo(
    prestamos_dni: list[_PrestamoVirtual],
    importe: Decimal,
    idprestamo_hint: Optional[int],
    prestamos_by_id: dict[int, _PrestamoVirtual],
    tolerancia_pct: float,
) -> tuple[Optional[_PrestamoVirtual], int, Optional[str]]:
    """Elige el prestamo Catalinas correspondiente a una fila no imputada."""
    if idprestamo_hint is not None and idprestamo_hint in prestamos_by_id:
        pv = prestamos_by_id[idprestamo_hint]
        mult, _ = _mejor_multiplicador_cuota(importe, pv.importe_cuota)
        return pv, mult, None

    if not prestamos_dni:
        return None, 1, None

    exactos: list[tuple[int, int, _PrestamoVirtual]] = []
    for pv in prestamos_dni:
        mult, diff = _mejor_multiplicador_cuota(importe, pv.importe_cuota)
        if diff <= EPSILON:
            prioridad = 0 if pv.saldo_actual > EPSILON else (1 if pv.saldo_inicial_mv > EPSILON else 2)
            exactos.append((prioridad, mult, pv))
        elif any(abs(c.saldo_restante - importe) <= EPSILON for c in pv.cuotas_pendientes):
            exactos.append((0, 1, pv))
    if exactos:
        exactos.sort(key=lambda item: (item[0], item[1], item[2].idprestamo))
        _, mult, pv = exactos[0]
        nota = f"Equivale a {mult} cuotas juntas." if mult > 1 else None
        return pv, mult, nota

    if tolerancia_pct > 0:
        dentro_tol: list[tuple[int, Decimal, int, _PrestamoVirtual]] = []
        for pv in prestamos_dni:
            mult, diff = _mejor_multiplicador_cuota(importe, pv.importe_cuota)
            esperado = pv.importe_cuota * mult
            if diff <= _margen_tolerancia(esperado, tolerancia_pct):
                prioridad = 0 if pv.saldo_actual > EPSILON else 1
                dentro_tol.append((prioridad, diff, mult, pv))
        if dentro_tol:
            dentro_tol.sort(key=lambda item: (item[0], item[1], item[3].idprestamo))
            _, diff, mult, pv = dentro_tol[0]
            esperado = pv.importe_cuota * mult
            sentido = "de más" if importe > esperado else "de menos"
            base = f"{mult} cuotas ({_fmt_pesos(esperado)})" if mult > 1 else f"la cuota ({_fmt_pesos(esperado)})"
            nota = f"Importe distinto a {base}: vinieron {_fmt_pesos(diff)} {sentido}."
            return pv, mult, nota

    con_saldo = [pv for pv in prestamos_dni if pv.saldo_actual > EPSILON]
    if con_saldo:
        mejor = min(con_saldo, key=lambda pv: _mejor_multiplicador_cuota(importe, pv.importe_cuota)[1])
        mult, _ = _mejor_multiplicador_cuota(importe, mejor.importe_cuota)
        nota = f"Pago distinto a la cuota ({_fmt_pesos(mejor.importe_cuota)}): asignado al préstamo activo con deuda."
        return mejor, mult, nota

    mejor_saldado = min(prestamos_dni, key=lambda pv: _mejor_multiplicador_cuota(importe, pv.importe_cuota)[1])
    mult, _ = _mejor_multiplicador_cuota(importe, mejor_saldado.importe_cuota)
    return mejor_saldado, mult, None


def _imputar_virtual_fifo(
    prestamo: _PrestamoVirtual,
    importe: Decimal,
) -> tuple[Decimal, Decimal, list[str]]:
    """Descuenta el importe de las cuotas impagas mas viejas (FIFO) y retorna (absorbido, sobrante, periodos)."""
    disponible = importe
    periodos_tocados: list[str] = []

    for cuota in prestamo.cuotas_pendientes:
        if disponible <= EPSILON:
            break
        if cuota.saldo_restante <= EPSILON:
            continue
        aplicado = min(cuota.saldo_restante, disponible)
        cuota.saldo_restante = (cuota.saldo_restante - aplicado).quantize(Decimal("0.01"))
        disponible = (disponible - aplicado).quantize(Decimal("0.01"))
        if cuota.periodohaber not in periodos_tocados:
            periodos_tocados.append(cuota.periodohaber)

    absorbido = (importe - disponible).quantize(Decimal("0.01"))
    sobrante = disponible if disponible > EPSILON else CERO
    return absorbido, sobrante, periodos_tocados


def _armar_observacion_pendiente(
    periodos_tocados: list[str],
    saldo_restante: Decimal,
    absorbido: Decimal,
    sobrante_parcial: Decimal,
    nota_match: Optional[str],
) -> str:
    etiqueta_cuota = "cuota" if len(periodos_tocados) == 1 else "cuotas"
    lista_per = _fmt_lista_periodos(periodos_tocados)

    if sobrante_parcial > CERO:
        cuerpo = (
            f"Cancela el saldo final del préstamo ({_fmt_pesos(absorbido)} en {etiqueta_cuota} {lista_per}) "
            f"y sobran {_fmt_pesos(sobrante_parcial)}."
        )
    elif saldo_restante <= EPSILON:
        cuerpo = f"Aplicar a {etiqueta_cuota} {lista_per}. Con esto el préstamo queda saldado."
    else:
        cuerpo = (
            f"Aplicar a {etiqueta_cuota} {lista_per}. "
            f"Quedarían {_fmt_pesos(saldo_restante)} pendientes en el préstamo."
        )

    return f"{cuerpo} {nota_match}" if nota_match else cuerpo


def simular_conciliacion_catalinas(
    filas_excel: list[CatalinasExcelFilaInput],
    lotes_oracle: list[LoteOracleInfo],
    cobros_oracle: list[CobroDetalleOracle],
    cuotas_mv: list[CuotaMvOracle],
    *,
    tolerancia_pct: float = 0.0,
    margen_dias_lote: int = 3,
) -> tuple[
    list[CatalinasLoteDetectado],
    CatalinasConciliacionResumen,
    list[CatalinasConciliacionFilaResult],
    list[CatalinasPrestamoReconstruido],
]:
    """Ejecuta el cruce 1 a 1 contra cobrodetalle y la simulacion virtual FIFO sobre cuotas reales."""
    mapa_lotes, lotes_detectados = resolver_lotes_por_fecha(
        [f.fecha for f in filas_excel],
        lotes_oracle,
        margen_dias_lote,
    )
    prestamos_by_id, prestamos_by_dni = _construir_prestamos_virtuales(cuotas_mv)

    pool_aplicados: dict[tuple[int, str], list[CobroDetalleOracle]] = defaultdict(list)
    pool_err_68: dict[tuple[int, str], list[CobroDetalleOracle]] = defaultdict(list)
    pool_err_m1: dict[tuple[int, str], list[CobroDetalleOracle]] = defaultdict(list)

    for mov in cobros_oracle:
        key = (mov.idcobro, mov.dni)
        if mov.idprestador == 68 and mov.idestadocobro == 2:
            pool_aplicados[key].append(mov)
        elif mov.idprestador == 68 and mov.idestadocobro in (1, 3):
            pool_err_68[key].append(mov)
        elif mov.idprestador == -1:
            pool_err_m1[key].append(mov)

    filas_ordenadas = sorted(filas_excel, key=lambda f: (f.fecha, f.archivo, f.fila_excel))

    # Emparejamiento previo en 2 pasadas: primero exactos (1 a 1 / agrupados),
    # luego tolerancia (si esta activa) para que diferencias chicas (ej. $0,26) no roben exactos.
    aplicados_por_idx: dict[int, tuple[int, list[CobroDetalleOracle]]] = {}
    for idx, fila in enumerate(filas_ordenadas):
        importe_dec = _dec(fila.importe)
        for lote_cand in mapa_lotes.get(fila.fecha, []):
            consumidos = _consumir_aplicado(
                pool_aplicados[(lote_cand.idcobro, fila.dni)],
                importe_dec,
                tolerancia_pct=0.0,
            )
            if consumidos:
                aplicados_por_idx[idx] = (lote_cand.idcobro, consumidos)
                break

    if tolerancia_pct > 0:
        for idx, fila in enumerate(filas_ordenadas):
            if idx in aplicados_por_idx:
                continue
            importe_dec = _dec(fila.importe)
            for lote_cand in mapa_lotes.get(fila.fecha, []):
                consumidos = _consumir_aplicado(
                    pool_aplicados[(lote_cand.idcobro, fila.dni)],
                    importe_dec,
                    tolerancia_pct=tolerancia_pct,
                )
                if consumidos:
                    aplicados_por_idx[idx] = (lote_cand.idcobro, consumidos)
                    break

    resultados: list[CatalinasConciliacionFilaResult] = []
    tot_excel = CERO
    imp_oracle = CERO
    imp_falta = CERO
    imp_sob_saldado = CERO
    imp_sob_sim = CERO
    imp_sin_prestamo = CERO
    cnt_oracle = 0
    cnt_falta = 0
    cnt_sob_saldado = 0
    cnt_sob_sim = 0
    cnt_sin_prestamo = 0

    for idx, fila in enumerate(filas_ordenadas):
        importe_dec = _dec(fila.importe)
        tot_excel += importe_dec
        lotes_fecha = mapa_lotes.get(fila.fecha, [])
        lote_ref = lotes_fecha[0] if lotes_fecha else None
        periodo_lote = lote_ref.periodo_haber if lote_ref else fila.fecha.replace("-", "")[:6]

        # Paso 1: Cobro APLICADO encontrado (exacto o dentro de tolerancia)
        if idx in aplicados_por_idx:
            idcobro_match, aplicados_consumidos = aplicados_por_idx[idx]
            primero = aplicados_consumidos[0]
            pid = primero.idprestamo
            pv = prestamos_by_id.get(pid) if pid is not None else None
            if pv is not None:
                pv.filas_imputadas_oracle += 1
                pv.importe_imputado_oracle += importe_dec
            periodos_aplic = sorted({m.periodohaber_cuota for m in aplicados_consumidos if m.periodohaber_cuota})
            suma_oracle = sum((m.importe for m in aplicados_consumidos), CERO)
            diff_oracle = (suma_oracle - importe_dec).quantize(Decimal("0.01"))
            if abs(diff_oracle) > EPSILON:
                obs = (
                    f"Aplicado en lote #{idcobro_match} por {_fmt_pesos(suma_oracle)} "
                    f"(diferencia de {_fmt_pesos(diff_oracle)} vs Excel)."
                )
            elif len(aplicados_consumidos) == 1:
                obs = f"Aplicado OK en lote #{idcobro_match}."
            else:
                obs = f"Aplicado OK en lote #{idcobro_match} (repartido en {len(aplicados_consumidos)} cuotas)."
            cnt_oracle += 1
            imp_oracle += importe_dec
            resultados.append(
                CatalinasConciliacionFilaResult(
                    archivo=fila.archivo,
                    fila_excel=fila.fila_excel,
                    dni=fila.dni,
                    nombre=fila.nombre,
                    importe=float(importe_dec),
                    fecha=fila.fecha,
                    prestador=fila.prestador,
                    categoria="IMPUTADO_ORACLE",
                    idcobro=idcobro_match,
                    periodo_haber_lote=periodo_lote,
                    estado_cobrodetalle="APLICADO",
                    idprestamo=pid,
                    estado_prestamo_mv=pv.estado_prestamo if pv else None,
                    cuota_asignada_periodo=" + ".join(_fmt_periodo(p) for p in periodos_aplic) if periodos_aplic else None,
                    cuotas_cubiertas=len(aplicados_consumidos),
                    importe_absorbido_deuda=0.0,
                    importe_sobrante=0.0,
                    saldo_restante_prestamo_post=float(pv.saldo_actual) if pv else None,
                    observacion=obs,
                )
            )
            continue

        # Paso 2: Buscar rastro en Error 68 / Sin Aplicar / Error -1 dentro de los lotes del periodo
        mov_no_aplic: Optional[CobroDetalleOracle] = None
        idcobro_match: Optional[int] = None
        for lote_cand in lotes_fecha:
            mov_no_aplic = _consumir_no_aplicado(
                pool_err_68[(lote_cand.idcobro, fila.dni)],
                importe_dec,
                tolerancia_pct=tolerancia_pct,
            )
            if mov_no_aplic is not None:
                idcobro_match = lote_cand.idcobro
                break
        if mov_no_aplic is None:
            for lote_cand in lotes_fecha:
                mov_no_aplic = _consumir_no_aplicado(
                    pool_err_m1[(lote_cand.idcobro, fila.dni)],
                    importe_dec,
                    tolerancia_pct=tolerancia_pct,
                )
                if mov_no_aplic is not None:
                    idcobro_match = lote_cand.idcobro
                    break

        idcobro = idcobro_match if idcobro_match is not None else (lote_ref.idcobro if lote_ref else None)
        estado_cd = _descripcion_estado_cobro(mov_no_aplic, lote_ref)
        idprestamo_hint = mov_no_aplic.idprestamo if (mov_no_aplic and mov_no_aplic.idprestador == 68) else None

        # Paso 3: Cruzar contra cuotas impagas reales del DNI
        prestamos_dni = prestamos_by_dni.get(fila.dni, [])
        pv_objetivo, _mult, nota_match = _seleccionar_prestamo_objetivo(
            prestamos_dni,
            importe_dec,
            idprestamo_hint,
            prestamos_by_id,
            tolerancia_pct,
        )

        if pv_objetivo is None:
            cnt_sin_prestamo += 1
            imp_sin_prestamo += importe_dec
            resultados.append(
                CatalinasConciliacionFilaResult(
                    archivo=fila.archivo,
                    fila_excel=fila.fila_excel,
                    dni=fila.dni,
                    nombre=fila.nombre,
                    importe=float(importe_dec),
                    fecha=fila.fecha,
                    prestador=fila.prestador,
                    categoria="SIN_PRESTAMO",
                    idcobro=idcobro,
                    periodo_haber_lote=periodo_lote,
                    estado_cobrodetalle=estado_cd,
                    observacion="Esta persona no tiene préstamos de Catalinas (Canal 12).",
                )
            )
            continue

        if pv_objetivo.saldo_inicial_mv <= EPSILON:
            pv_objetivo.filas_sobrante += 1
            pv_objetivo.importe_sobrante += importe_dec
            cnt_sob_saldado += 1
            imp_sob_saldado += importe_dec
            otros_con_saldo = [
                f"#{p.idprestamo}"
                for p in prestamos_dni
                if p.idprestamo != pv_objetivo.idprestamo and p.saldo_actual > EPSILON
            ]
            obs = f"El préstamo #{pv_objetivo.idprestamo} ya está totalmente saldado."
            if otros_con_saldo:
                obs += f" Ojo: esta persona tiene otros préstamos con deuda ({', '.join(otros_con_saldo)})."
            resultados.append(
                CatalinasConciliacionFilaResult(
                    archivo=fila.archivo,
                    fila_excel=fila.fila_excel,
                    dni=fila.dni,
                    nombre=fila.nombre,
                    importe=float(importe_dec),
                    fecha=fila.fecha,
                    prestador=fila.prestador,
                    categoria="SOBRANTE_SALDADO",
                    idcobro=idcobro,
                    periodo_haber_lote=periodo_lote,
                    estado_cobrodetalle=estado_cd,
                    idprestamo=pv_objetivo.idprestamo,
                    estado_prestamo_mv=pv_objetivo.estado_prestamo,
                    importe_absorbido_deuda=0.0,
                    importe_sobrante=float(importe_dec),
                    saldo_restante_prestamo_post=0.0,
                    observacion=obs,
                )
            )
            continue

        if pv_objetivo.saldo_actual <= EPSILON:
            pv_objetivo.filas_sobrante += 1
            pv_objetivo.importe_sobrante += importe_dec
            cnt_sob_sim += 1
            imp_sob_sim += importe_dec
            resultados.append(
                CatalinasConciliacionFilaResult(
                    archivo=fila.archivo,
                    fila_excel=fila.fila_excel,
                    dni=fila.dni,
                    nombre=fila.nombre,
                    importe=float(importe_dec),
                    fecha=fila.fecha,
                    prestador=fila.prestador,
                    categoria="SOBRANTE_SIMULACION",
                    idcobro=idcobro,
                    periodo_haber_lote=periodo_lote,
                    estado_cobrodetalle=estado_cd,
                    idprestamo=pv_objetivo.idprestamo,
                    estado_prestamo_mv=pv_objetivo.estado_prestamo,
                    importe_absorbido_deuda=0.0,
                    importe_sobrante=float(importe_dec),
                    saldo_restante_prestamo_post=0.0,
                    observacion=(
                        f"La deuda del préstamo #{pv_objetivo.idprestamo} ya quedó cubierta "
                        "con rendiciones anteriores cargadas."
                    ),
                )
            )
            continue

        absorbido, sobrante_parcial, periodos_tocados = _imputar_virtual_fifo(pv_objetivo, importe_dec)
        pv_objetivo.filas_simuladas += 1
        pv_objetivo.importe_simulado += absorbido
        cnt_falta += 1
        imp_falta += absorbido
        if sobrante_parcial > CERO:
            pv_objetivo.filas_sobrante += 1
            pv_objetivo.importe_sobrante += sobrante_parcial
            imp_sob_sim += sobrante_parcial

        obs = _armar_observacion_pendiente(
            periodos_tocados=periodos_tocados,
            saldo_restante=pv_objetivo.saldo_actual,
            absorbido=absorbido,
            sobrante_parcial=sobrante_parcial,
            nota_match=nota_match,
        )

        categoria: CategoriaConciliacion = "FALTA_IMPUTAR"
        resultados.append(
            CatalinasConciliacionFilaResult(
                archivo=fila.archivo,
                fila_excel=fila.fila_excel,
                dni=fila.dni,
                nombre=fila.nombre,
                importe=float(importe_dec),
                fecha=fila.fecha,
                prestador=fila.prestador,
                categoria=categoria,
                idcobro=idcobro,
                periodo_haber_lote=periodo_lote,
                estado_cobrodetalle=estado_cd,
                idprestamo=pv_objetivo.idprestamo,
                estado_prestamo_mv=pv_objetivo.estado_prestamo,
                cuota_asignada_periodo=" + ".join(_fmt_periodo(p) for p in periodos_tocados) if periodos_tocados else None,
                cuotas_cubiertas=len(periodos_tocados),
                importe_absorbido_deuda=float(absorbido),
                importe_sobrante=float(sobrante_parcial),
                saldo_restante_prestamo_post=float(pv_objetivo.saldo_actual),
                observacion=obs,
            )
        )

    reconstruidos = [
        CatalinasPrestamoReconstruido(
            dni=pv.dni,
            nombre_persona=pv.nombre_persona,
            idprestamo=pv.idprestamo,
            estado_prestamo_mv=pv.estado_prestamo,
            importe_cuota=float(pv.importe_cuota),
            cuotas_impagas_inicial=pv.cuotas_impagas_inicial,
            saldo_mv_inicial=float(pv.saldo_inicial_mv),
            filas_imputadas_oracle=pv.filas_imputadas_oracle,
            importe_imputado_oracle=float(pv.importe_imputado_oracle),
            filas_simuladas=pv.filas_simuladas,
            importe_simulado=float(pv.importe_simulado),
            cuotas_impagas_residual=pv.cuotas_impagas_actuales,
            saldo_mv_residual=float(pv.saldo_actual),
            filas_sobrante=pv.filas_sobrante,
            importe_sobrante=float(pv.importe_sobrante),
        )
        for pv in sorted(
            prestamos_by_id.values(),
            key=lambda item: (-float(item.importe_sobrante), -float(item.importe_simulado), item.dni, item.idprestamo),
        )
    ]

    saldo_mv_inicial_total = sum((pv.saldo_inicial_mv for pv in prestamos_by_id.values()), CERO)
    saldo_mv_residual_total = sum((pv.saldo_actual for pv in prestamos_by_id.values()), CERO)

    resumen = CatalinasConciliacionResumen(
        total_filas=len(resultados),
        total_importe_excel=float(tot_excel),
        imputadas_oracle=cnt_oracle,
        importe_imputado_oracle=float(imp_oracle),
        falta_imputar_deuda=cnt_falta,
        importe_falta_imputar_deuda=float(imp_falta),
        sobrante_saldado=cnt_sob_saldado,
        importe_sobrante_saldado=float(imp_sob_saldado),
        sobrante_post_simulacion=cnt_sob_sim,
        importe_sobrante_post_simulacion=float(imp_sob_sim),
        sin_prestamo=cnt_sin_prestamo,
        importe_sin_prestamo=float(imp_sin_prestamo),
        saldo_mv_inicial_dnis=float(saldo_mv_inicial_total),
        saldo_mv_residual_dnis=float(saldo_mv_residual_total),
    )

    return lotes_detectados, resumen, resultados, reconstruidos
