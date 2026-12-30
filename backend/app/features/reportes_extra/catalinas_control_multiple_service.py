"""Servicio solo lectura para Reporte 08: Control Multiple Excel Catalinas.

Controla varios Excel en una sola corrida para que un mismo pago o cuota no se use dos veces.
El calculo es el del Reporte 04. Antes se apartan las filas que ya estan en el historial de
imputaciones, y despues las que tienen un pago que el 04 no reconoce: esas las decide una persona.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal
from typing import Callable, Literal, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from app.features.reportes_extra.catalinas_conciliacion_engine import (
    EPSILON,
    CobroDetalleOracle,
    CuotaMvOracle,
    LoteOracleInfo,
    _fmt_periodo,
    _fmt_pesos,
)
from app.features.reportes_extra.catalinas_conciliacion_service import _cargar_cuotas_mv_por_dnis
from app.features.reportes_extra.catalinas_control_simple_service import (
    CERO,
    CatalinasControlSimpleFilaResult,
    CatalinasControlSimpleResponse,
    _cargar_cobros_detalle_en_lotes,
    _cargar_lotes_desde_periodo,
    _cargar_mapa_cuotas_por_prestamos,
    _cargar_periodos_con_lote,
    _dec,
    _formatear_numero_cuota,
    evaluar_control_simple_catalinas,
)
from app.features.reportes_extra.catalinas_cuotas_partidas import (
    TipoAvisoPartes,
    detectar_cuotas_partidas,
)
from app.features.reportes_extra.catalinas_imputaciones_historial import (
    OrigenImputacion,
    centavos,
    ubicar_en_filas,
)
from app.features.reportes_extra.catalinas_imputaciones_model import CatalinasImputacion
from app.features.reportes_extra.catalinas_pagos_previos import (
    PagoPrevio,
    clave_contenido,
    detectar_pagos_previos,
    pagos_de_otro_haber,
    pagos_sin_usar,
    recibido_despues,
)
from app.features.reportes_extra.catalinas_schemas import (
    CatalinasExcelFilaInput,
    CatalinasLoteDetectado,
)

GrupoControlMultiple = Literal["COBRADO", "IMPUTABLE", "REVISAR"]


class CatalinasControlMultipleRequest(BaseModel):
    """Filas de uno o varios Excel. `archivo` + `fila_excel` identifican cada fila."""

    filas: list[CatalinasExcelFilaInput] = Field(..., min_length=1, max_length=15000)
    haber_estricto: bool = Field(
        default=False,
        description="True: solo compara contra el haber de cada fila. False: busca tambien en posteriores.",
    )
    tolerancia_pct: float = Field(default=0.05, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validar_filas_unicas(self) -> "CatalinasControlMultipleRequest":
        if len({(f.archivo, f.fila_excel) for f in self.filas}) != len(self.filas):
            raise ValueError("Hay filas repetidas para un mismo archivo. Quite el archivo duplicado.")
        return self


class AvisoPartes(BaseModel):
    """Aviso para el operador. No cambia el grupo de la fila ni lo que entra al CSV."""

    tipo: TipoAvisoPartes
    texto: str
    idprestamo: int
    importe_cuota: float
    numero_grupo: Optional[int] = None
    cuota_disponible: Optional[str] = None
    falta: float = 0.0


class PagoAConfirmar(BaseModel):
    """Pago de Oracle deducido por importe y todavia fuera del historial.

    En una fila REVISAR puede ser de otra. En una COBRADO es de otro haber pero a la cuota del mes:
    conviene guardarlo para que un Excel posterior no lo tome.
    """

    idcobro: int
    idcobroreg: int
    periodo_haber_lote: str
    fecha_recepcion: Optional[str] = None
    idprestamo: int
    haber_cuota: Optional[str] = None
    importe: float


class ImputacionRegistrada(BaseModel):
    """Lo que dice el historial propio sobre la fila."""

    operacion: str
    origen: OrigenImputacion
    usuario: str
    fecha: str
    en_oracle: bool


class CatalinasControlMultipleFilaResult(CatalinasControlSimpleFilaResult):
    """Fila del control con su archivo de origen y el grupo de accion."""

    archivo: str
    grupo: GrupoControlMultiple
    posible_reenvio: bool = False
    aviso: Optional[AvisoPartes] = None
    pago_a_confirmar: Optional[PagoAConfirmar] = None
    imputacion: Optional[ImputacionRegistrada] = None


class TotalGrupo(BaseModel):
    cantidad: int = 0
    importe: float = 0.0


class TotalImputable(TotalGrupo):
    importe_csv: float = 0.0


class ResumenControlMultiple(BaseModel):
    """Totales de un archivo, o de todos cuando `archivo` esta vacio."""

    archivo: str = ""
    haberes: list[str]
    total: TotalGrupo
    cobrado: TotalGrupo
    cobrado_otro_periodo: TotalGrupo
    imputable_exacto: TotalImputable
    imputable_flexible: TotalImputable
    revisar: TotalGrupo


class CatalinasControlMultipleResponse(BaseModel):
    haber_estricto: bool
    tolerancia_pct: float
    lotes_detectados: list[CatalinasLoteDetectado]
    periodos_sin_lote: list[str]
    meses_sin_excel: list[str]
    resumen: ResumenControlMultiple
    archivos: list[ResumenControlMultiple]
    filas: list[CatalinasControlMultipleFilaResult]


@dataclass
class DatosOracle:
    """Todo lo que se lee de Oracle para una corrida."""

    lotes: list[LoteOracleInfo]
    cobros: list[CobroDetalleOracle]
    cuotas: list[CuotaMvOracle]
    max_cuota_por_lote: dict[int, str] = field(default_factory=dict)
    registros_por_lote: dict[int, int] = field(default_factory=dict)
    periodos_con_lote: set[str] = field(default_factory=set)
    mapa_cuotas: dict[tuple[int, str], tuple[int, int]] = field(default_factory=dict)


def cargar_datos_oracle(periodo_desde: str, dnis: list[str]) -> DatosOracle:
    """Lee siempre los lotes posteriores, tambien con haber estricto: ahi estan las imputaciones."""
    lotes, max_cuotas, registros = _cargar_lotes_desde_periodo(periodo_desde)
    cobros = _cargar_cobros_detalle_en_lotes(sorted({lote.idcobro for lote in lotes}), dnis)
    prestamos = sorted(
        {
            c.idprestamo
            for c in cobros
            if c.idprestador == 68 and c.idestadocobro == 2 and c.idprestamo is not None
        }
    )
    return DatosOracle(
        lotes=lotes,
        cobros=cobros,
        cuotas=_cargar_cuotas_mv_por_dnis(dnis),
        max_cuota_por_lote=max_cuotas,
        registros_por_lote=registros,
        periodos_con_lote=_cargar_periodos_con_lote(),
        mapa_cuotas=_cargar_mapa_cuotas_por_prestamos(prestamos),
    )


def _describir_pago(pago: CobroDetalleOracle, lote: LoteOracleInfo) -> str:
    return (
        f"{_fmt_pesos(pago.importe)} en el lote #{lote.idcobro} (haber "
        f"{_fmt_periodo(lote.periodo_haber)}) a la cuota {_fmt_periodo(pago.periodohaber_cuota)} "
        f"del préstamo #{pago.idprestamo}"
    )


def calcular_meses_sin_excel(
    filas: list[CatalinasExcelFilaInput], lotes: list[LoteOracleInfo]
) -> list[str]:
    """Meses entre el primer Excel cargado y el ultimo lote de Oracle que no tienen Excel."""
    cargados = {f.fecha[:7] for f in filas}
    anio, mes = map(int, min(cargados).split("-"))
    ultimo = max([_fmt_periodo(lote.periodo_haber) for lote in lotes] + [max(cargados)])
    faltan: list[str] = []
    while (actual := f"{anio}-{mes:02}") <= ultimo:
        if actual not in cargados:
            faltan.append(actual)
        anio, mes = (anio + 1, 1) if mes == 12 else (anio, mes + 1)
    return faltan


@dataclass
class Evaluacion:
    control: CatalinasControlSimpleResponse
    libres: list[CobroDetalleOracle]
    cuotas: list[CuotaMvOracle]
    # Por numero de fila corrido.
    a_confirmar: dict[int, PagoAConfirmar]
    registradas: dict[int, ImputacionRegistrada]
    meses_sin_excel: list[str]


def _pago_de_registro(
    registro: CatalinasImputacion,
    cobros: list[CobroDetalleOracle],
    lotes: dict[int, LoteOracleInfo],
) -> Optional[CobroDetalleOracle]:
    # Un dia de margen: el historial guarda hora UTC y Oracle solo la fecha.
    desde = (registro.creado_en - timedelta(days=1)).strftime("%Y-%m-%d")
    for c in cobros:
        if c.idprestador != 68 or c.idestadocobro != 2:
            continue
        if registro.origen == "CONFIRMADA":
            if (c.idcobro, c.idcobroreg) == (registro.idcobro, registro.idcobroreg):
                return c
        elif (
            c.idprestamo == registro.idprestamo
            and c.periodohaber_cuota == registro.haber_cuota
            and abs(centavos(c.importe) - registro.importe_imputado_centavos) <= 1
            and lotes[c.idcobro].fecha_recepcion >= desde
        ):
            return c
    return None


def _fila_registrada(
    fila: CatalinasExcelFilaInput,
    registro: CatalinasImputacion,
    pago: Optional[CobroDetalleOracle],
    datos: DatosOracle,
    lotes: dict[int, LoteOracleInfo],
) -> CatalinasControlSimpleFilaResult:
    cuando = (registro.creado_en - timedelta(hours=3)).strftime("%d/%m/%Y %H:%M")
    base = {
        "fila_excel": fila.fila_excel,
        "fecha": fila.fecha,
        "dni": fila.dni,
        "nombre": fila.nombre,
        "importe": float(fila.importe),
        "idprestamo": registro.idprestamo,
        "cuota_periodo": _fmt_periodo(registro.haber_cuota) if registro.haber_cuota else None,
    }
    if pago is None:
        que = (
            f"Ya salió en el CSV del {cuando} ({registro.usuario})"
            if registro.origen == "CSV"
            else f"Pago confirmado el {cuando} ({registro.usuario})"
        )
        return CatalinasControlSimpleFilaResult(
            **base,
            estado="NO_COBRADO",
            subestado_flexible="ATENCION",
            detalle_oracle=(
                f"{que}, pero todavía no figura aplicado en Oracle. No volver a imputar sin verificar."
            ),
        )
    lote = lotes[pago.idcobro]
    diferencia = _dec(fila.importe) - pago.importe
    hay_diferencia = abs(diferencia) > EPSILON
    que = "Imputada por el CSV" if registro.origen == "CSV" else "Pago confirmado a mano"
    return CatalinasControlSimpleFilaResult(
        **base,
        estado="COBRADO",
        cobrado_en_otro_periodo=lote.periodo_haber != fila.fecha[:7].replace("-", ""),
        importe_cercano=float(pago.importe) if hay_diferencia else None,
        diferencia_importe=float(diferencia) if hay_diferencia else None,
        diferencia_pct=(
            round(float(abs(diferencia) / pago.importe * 100), 2) if hay_diferencia else None
        ),
        idcobro=lote.idcobro,
        periodo_haber_lote=lote.periodo_haber,
        fecha_recepcion_lote=lote.fecha_recepcion or None,
        numero_cuota=_formatear_numero_cuota(pago.idprestamo, [pago], datos.mapa_cuotas),
        detalle_oracle=(
            f"{que} el {cuando} ({registro.usuario}). Aplicado por {_fmt_pesos(pago.importe)} "
            f"en haber {_fmt_periodo(lote.periodo_haber)}"
        ),
    )


def _marcar_a_confirmar(
    fila: CatalinasControlSimpleFilaResult, previo: PagoPrevio, faltan: list[str]
) -> CatalinasControlSimpleFilaResult:
    pago, lote = previo.pago, previo.lote
    posibles = [m for m in faltan if m <= _fmt_periodo(lote.periodo_haber)]
    aclaracion = (
        f" Puede ser de un Excel sin cargar: {', '.join(posibles[:6])}{'…' if len(posibles) > 6 else ''}."
        if posibles
        else ""
    )
    return fila.model_copy(
        update={
            "estado": "NO_COBRADO",
            "cobrado_en_otro_periodo": False,
            "subestado_flexible": "ATENCION",
            "haber_imputacion_csv": None,
            "importe_imputacion_csv": None,
            "idprestamo": pago.idprestamo,
            "cuota_periodo": _fmt_periodo(pago.periodohaber_cuota) if pago.periodohaber_cuota else None,
            "detalle_oracle": (
                f"Puede estar ya pagada: hay {_describir_pago(pago, lote)}.{aclaracion} "
                "Confirmar o descartar antes de imputar."
            ),
        }
    )


def evaluar_con_historial(
    originales: list[CatalinasExcelFilaInput],
    datos: DatosOracle,
    registros: list[CatalinasImputacion],
    *,
    haber_estricto: bool,
    tolerancia_pct: float,
) -> Evaluacion:
    """Historial, calculo del 04 y pagos por confirmar, en ese orden.

    `originales` llega ordenada. Los resultados usan un numero de fila corrido desde 1.
    """
    filas = [f.model_copy(update={"fila_excel": n}) for n, f in enumerate(originales, start=1)]
    lotes = {lote.idcobro: lote for lote in datos.lotes}
    faltan = calcular_meses_sin_excel(filas, datos.lotes)

    # 1) Lo registrado se saca del calculo: ni sus pagos ni sus cuotas quedan para otra fila,
    #    aunque el Excel del que salieron no este cargado.
    activos = [x for x in registros if x.origen != "DESCARTADA"]
    cobros = list(datos.cobros)
    pago_de: dict[int, Optional[CobroDetalleOracle]] = {}
    for registro in activos:
        pago = _pago_de_registro(registro, cobros, lotes)
        pago_de[id(registro)] = pago
        if pago is not None:
            cobros.remove(pago)
    en_camino = {
        (x.idprestamo, x.haber_cuota) for x in activos if x.origen == "CSV" and pago_de[id(x)] is None
    }
    datos = replace(
        datos,
        cuotas=[c for c in datos.cuotas if (c.idprestamo, c.periodohaber) not in en_camino],
    )

    resultados: dict[int, CatalinasControlSimpleFilaResult] = {}
    registradas: dict[int, ImputacionRegistrada] = {}

    def a_registrada(registro: CatalinasImputacion, en_oracle: bool) -> ImputacionRegistrada:
        return ImputacionRegistrada(
            operacion=registro.operacion,
            origen=registro.origen,
            usuario=registro.usuario,
            fecha=registro.creado_en.isoformat(),
            en_oracle=en_oracle,
        )

    for i, registro in ubicar_en_filas(originales, activos).items():
        numero = filas[i].fila_excel
        pago = pago_de[id(registro)]
        resultados[numero] = _fila_registrada(filas[i], registro, pago, datos, lotes)
        registradas[numero] = a_registrada(registro, pago is not None)

    def evaluar(
        entrada: list[CatalinasExcelFilaInput], disponibles: list[CobroDetalleOracle]
    ) -> CatalinasControlSimpleResponse:
        return evaluar_control_simple_catalinas(
            filas_excel=entrada,
            lotes_oracle=datos.lotes,
            cobros_oracle=disponibles,
            haber_estricto=haber_estricto,
            usar_margen_flexible=True,
            tolerancia_pct=tolerancia_pct,
            cuotas_oracle=datos.cuotas,
            max_cuota_por_lote=datos.max_cuota_por_lote,
            periodos_con_lote_oracle=datos.periodos_con_lote,
            cant_registros_por_lote=datos.registros_por_lote,
            mapa_cuotas_oracle=datos.mapa_cuotas,
        )

    # 2) Calculo del 04 para lo demas.
    resto = [f for f in filas if f.fila_excel not in resultados]
    control = evaluar(resto, cobros)

    # 3) Pagos que coinciden pero no se puede asegurar que sean de la fila.
    descartados: dict[tuple[str, str, Decimal], set[tuple[int, int]]] = defaultdict(set)
    for x in registros:
        if x.origen == "DESCARTADA":
            clave = (x.dni, x.fecha[:7], _dec(Decimal(x.importe_centavos) / 100))
            descartados[clave].add((x.idcobro, x.idcobroreg))
    libres = pagos_sin_usar(control.filas, cobros)
    previos = detectar_pagos_previos(
        control.filas, libres, lotes, datos.registros_por_lote, tolerancia_pct, descartados
    )
    # Lote de otro haber a una cuota que tampoco es la del mes: el 04 lo acepta, pero es dudoso.
    dudosas = {
        i: previo
        for i, previo in pagos_de_otro_haber(control.filas, cobros, lotes).items()
        if control.filas[i].fecha[:7] not in control.filas[i].cuota_periodo
    }

    def a_pago(previo: PagoPrevio) -> PagoAConfirmar:
        pago = previo.pago
        return PagoAConfirmar(
            idcobro=pago.idcobro,
            idcobroreg=pago.idcobroreg,
            periodo_haber_lote=previo.lote.periodo_haber,
            fecha_recepcion=previo.lote.fecha_recepcion or None,
            idprestamo=pago.idprestamo or 0,
            haber_cuota=pago.periodohaber_cuota,
            importe=float(pago.importe),
        )

    a_confirmar: dict[int, PagoAConfirmar] = {}
    usados: set[tuple[int, int]] = set()
    for i, previo in (previos | dudosas).items():
        fila, pago = control.filas[i], previo.pago
        usados.add((pago.idcobro, pago.idcobroreg))
        if (pago.idcobro, pago.idcobroreg) in descartados.get(clave_contenido(fila), ()):
            continue  # Cobrada segun el 04, pero alguien ya dijo que ese pago no es suyo.
        resultados[fila.fila_excel] = _marcar_a_confirmar(fila, previo, faltan)
        a_confirmar[fila.fila_excel] = a_pago(previo)

    # 4) Se recalcula sin ellas para que las demas tomen la cuota impaga mas vieja.
    if usados:
        resto = [f for f in filas if f.fila_excel not in resultados]
        nuevo = evaluar(resto, [c for c in cobros if (c.idcobro, c.idcobroreg) not in usados])
        resultados |= {f.fila_excel: f for f in nuevo.filas}
    else:
        resultados |= {f.fila_excel: f for f in control.filas}
    cobradas = [
        f
        for numero, f in sorted(resultados.items())
        if numero not in registradas and numero not in a_confirmar
    ]
    for i, previo in pagos_de_otro_haber(cobradas, cobros, lotes).items():
        a_confirmar[cobradas[i].fila_excel] = a_pago(previo)
    # El descarte no cambia el resultado de la fila; se informa para poder deshacerlo.
    descartes = [x for x in registros if x.origen == "DESCARTADA"]
    for i, registro in ubicar_en_filas(originales, descartes).items():
        registradas.setdefault(filas[i].fila_excel, a_registrada(registro, True))
    return Evaluacion(
        control=control.model_copy(update={"filas": [resultados[n] for n in sorted(resultados)]}),
        libres=libres,
        cuotas=datos.cuotas,
        a_confirmar=a_confirmar,
        registradas=registradas,
        meses_sin_excel=faltan,
    )


def ordenar_filas_control_multiple(
    filas: list[CatalinasExcelFilaInput],
) -> list[CatalinasExcelFilaInput]:
    """Ordena por haber de la fila. Con un solo archivo respeta su orden, igual que el Reporte 04."""
    if len({f.archivo for f in filas}) == 1:
        return sorted(filas, key=lambda f: f.fila_excel)
    return sorted(filas, key=lambda f: (f.fecha[:7], f.archivo, f.fila_excel))


def _totalizar(
    filas: list[CatalinasControlMultipleFilaResult], archivo: str = ""
) -> ResumenControlMultiple:
    def suma(items: list[CatalinasControlMultipleFilaResult]) -> dict[str, float]:
        return {
            "cantidad": len(items),
            "importe": float(sum((_dec(f.importe) for f in items), CERO)),
        }

    def imputable(subestado: str) -> TotalImputable:
        items = [f for f in filas if f.grupo == "IMPUTABLE" and f.subestado_flexible == subestado]
        total_csv: Decimal = sum((_dec(f.importe_imputacion_csv or 0) for f in items), CERO)
        return TotalImputable(**suma(items), importe_csv=float(total_csv))

    cobradas = [f for f in filas if f.grupo == "COBRADO"]
    return ResumenControlMultiple(
        archivo=archivo,
        haberes=sorted({f.fecha[:7] for f in filas}),
        total=TotalGrupo(**suma(filas)),
        cobrado=TotalGrupo(**suma(cobradas)),
        cobrado_otro_periodo=TotalGrupo(**suma([f for f in cobradas if f.cobrado_en_otro_periodo])),
        imputable_exacto=imputable("IMPORTE_EXACTO"),
        imputable_flexible=imputable("DENTRO_FLEXIBLE"),
        revisar=TotalGrupo(**suma([f for f in filas if f.grupo == "REVISAR"])),
    )


def _frenar_partes_ya_pagadas(
    filas: list[CatalinasControlMultipleFilaResult],
    datos: DatosOracle,
    libres: list[CobroDetalleOracle],
) -> None:
    """Si las filas que juntas completan una cuota ya tienen un pago por el total, no se imputan."""
    lotes = {lote.idcobro: lote for lote in datos.lotes}
    grupos: dict[int, list[CatalinasControlMultipleFilaResult]] = defaultdict(list)
    for f in filas:
        if f.aviso and f.aviso.numero_grupo is not None:
            grupos[f.aviso.numero_grupo].append(f)
    for miembros in grupos.values():
        if any(f.grupo == "COBRADO" for f in miembros):
            continue
        importe = _dec(miembros[0].aviso.importe_cuota)
        ultima = max(f.fecha for f in miembros)
        pago = next(
            (
                c
                for c in libres
                if c.dni == miembros[0].dni
                and abs(c.importe - importe) <= EPSILON
                and recibido_despues(lotes[c.idcobro], ultima)
            ),
            None,
        )
        if pago is None:
            continue
        libres.remove(pago)
        nota = f"Entre todas pueden estar ya pagadas: hay {_describir_pago(pago, lotes[pago.idcobro])}."
        for f in miembros:
            f.aviso.cuota_disponible = None
            f.aviso.texto = f"{f.aviso.texto} {nota}"
            if f.grupo == "IMPUTABLE":
                f.grupo = "REVISAR"
                f.subestado_flexible = "ATENCION"
                f.haber_imputacion_csv = f.importe_imputacion_csv = None


def agrupar_control_multiple(
    filas_ordenadas: list[CatalinasExcelFilaInput],
    evaluacion: Evaluacion,
    datos_oracle: DatosOracle,
) -> CatalinasControlMultipleResponse:
    """Devuelve a cada resultado su archivo y fila original, y separa imputable de revisar."""
    control = evaluacion.control
    archivos_por_clave: dict[tuple[str, Decimal, str], set[str]] = defaultdict(set)
    for f in filas_ordenadas:
        archivos_por_clave[(f.dni, _dec(f.importe), f.fecha[:7])].add(f.archivo)

    resultados: list[CatalinasControlMultipleFilaResult] = []
    for res in control.filas:
        origen = filas_ordenadas[res.fila_excel - 1]
        datos = res.model_dump()
        datos.update(archivo=origen.archivo, fila_excel=origen.fila_excel)
        grupo: GrupoControlMultiple = "REVISAR"
        if res.estado == "COBRADO":
            grupo = "COBRADO"
        elif res.haber_imputacion_csv is not None and res.importe_imputacion_csv is not None:
            grupo = "IMPUTABLE"
            otros = archivos_por_clave[(origen.dni, _dec(origen.importe), origen.fecha[:7])] - {
                origen.archivo
            }
            if otros:
                # Puede ser el mismo pago informado dos veces: no se imputa sin que alguien lo mire.
                grupo = "REVISAR"
                datos.update(
                    subestado_flexible="ATENCION",
                    haber_imputacion_csv=None,
                    importe_imputacion_csv=None,
                    posible_reenvio=True,
                    detalle_oracle=(
                        "Posible reenvío: misma persona, importe y mes también en "
                        f"{', '.join(sorted(otros))} — {res.detalle_oracle}"
                    ),
                )
        resultados.append(
            CatalinasControlMultipleFilaResult(
                **datos,
                grupo=grupo,
                pago_a_confirmar=evaluacion.a_confirmar.get(res.fila_excel),
                imputacion=evaluacion.registradas.get(res.fila_excel),
            )
        )

    # Las que esperan una confirmacion o que el CSV entre en Oracle no son partes de otra cuota.
    definidas = [
        f
        for f in resultados
        if (f.pago_a_confirmar is None or f.grupo == "COBRADO")
        and (f.imputacion is None or f.imputacion.en_oracle)
    ]
    avisos = detectar_cuotas_partidas(definidas, evaluacion.cuotas)
    for i, aviso in avisos.items():
        definidas[i].aviso = AvisoPartes(
            tipo=aviso.tipo,
            texto=aviso.texto,
            idprestamo=aviso.idprestamo,
            importe_cuota=float(aviso.importe_cuota),
            numero_grupo=aviso.numero_grupo,
            cuota_disponible=aviso.cuota_disponible,
            falta=float(aviso.falta),
        )

    _frenar_partes_ya_pagadas(definidas, datos_oracle, evaluacion.libres)

    por_archivo: dict[str, list[CatalinasControlMultipleFilaResult]] = defaultdict(list)
    for fila in resultados:
        por_archivo[fila.archivo].append(fila)

    return CatalinasControlMultipleResponse(
        haber_estricto=control.haber_estricto,
        tolerancia_pct=control.tolerancia_pct,
        lotes_detectados=control.lotes_detectados,
        periodos_sin_lote=control.periodos_sin_lote,
        meses_sin_excel=evaluacion.meses_sin_excel,
        resumen=_totalizar(resultados),
        archivos=[_totalizar(filas, archivo) for archivo, filas in por_archivo.items()],
        filas=resultados,
    )


class CatalinasControlMultipleService:
    """Ejecuta el Reporte 08 reutilizando las consultas y el calculo del Reporte 04."""

    def __init__(
        self,
        cargar_historial: Callable[[list[str]], list[CatalinasImputacion]],
        cargar_datos: Callable[[str, list[str]], DatosOracle] = cargar_datos_oracle,
    ):
        self.cargar_historial = cargar_historial
        self.cargar_datos = cargar_datos

    def controlar(self, req: CatalinasControlMultipleRequest) -> CatalinasControlMultipleResponse:
        ordenadas = ordenar_filas_control_multiple(req.filas)
        dnis = sorted({f.dni for f in ordenadas})
        try:
            datos = self.cargar_datos(min(f.fecha for f in ordenadas)[:7].replace("-", ""), dnis)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        evaluacion = evaluar_con_historial(
            ordenadas,
            datos,
            # Se lee despues de Oracle, que tarda: asi incluye lo que otro registro mientras tanto.
            self.cargar_historial(dnis),
            haber_estricto=req.haber_estricto,
            tolerancia_pct=req.tolerancia_pct,
        )
        return agrupar_control_multiple(ordenadas, evaluacion, datos)
