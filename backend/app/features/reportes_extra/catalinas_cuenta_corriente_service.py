"""Reporte 09: arma la cuenta de cada persona de Huarpes y la explica. Solo consulta."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable
from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel

from app.features.reportes_extra.catalinas_conciliacion_engine import _fmt_periodo
from app.features.reportes_extra.catalinas_conciliacion_engine import _fmt_pesos as _pesos
from app.features.reportes_extra.catalinas_control_multiple_service import (
    DatosOracle,
    _pago_de_registro,
    calcular_meses_sin_excel,
    cargar_datos_oracle,
)
from app.features.reportes_extra.catalinas_cuenta_corriente import (
    UN_PESO,
    Certeza,
    ClaveCuota,
    ClavePago,
    Cuenta,
    Cuota,
    EstadoCuenta,
    Fijas,
    Fila,
    Pago,
    TipoPropuesta,
    Vinculo,
    armar_cuenta,
    cuotas_pagadas_de_mas,
    parece_tipeo,
)
from app.features.reportes_extra.catalinas_imputaciones_historial import centavos, ubicar_en_filas
from app.features.reportes_extra.catalinas_imputaciones_model import CatalinasImputacion
from app.features.reportes_extra.catalinas_pagos_previos import REGISTROS_LOTE_MASIVO
from app.features.reportes_extra.catalinas_rendiciones import FilaRendida

SituacionFila = Literal["PAGADA", "PAGADA_EN_PARTE", "EN_CSV", "PROPUESTA", "SIN_CUOTA"]
SituacionPago = Literal["CON_FILA", "SIN_FILA", "ESPERA_EXCEL"]


class FilaCuenta(BaseModel):
    archivo: str
    fila_excel: int
    fecha: str
    importe: float
    situacion: SituacionFila
    certeza: Optional[Certeza] = None
    propuesta: Optional[TipoPropuesta] = None
    detalle: str


class PagoCuenta(BaseModel):
    idcobro: int
    idcobroreg: int
    haber_lote: str
    recibido: str
    importe: float
    situacion: SituacionPago
    detalle: str


class CuotaCuenta(BaseModel):
    idprestamo: int
    haber_cuota: str
    importe: float
    saldo: float
    pagos: list[PagoCuenta]
    propuesto: float  # lo que cubririan las filas todavia sin imputar


class MesCuenta(BaseModel):
    mes: str
    rendido: float
    aplicado: float  # segun el haber del lote
    sin_excel: bool


class PersonaCuenta(BaseModel):
    dni: str
    nombre: str
    estado: EstadoCuenta
    rendido: float
    aplicado: float
    diferencia: float  # rendido menos aplicado
    espera_excel: float
    propuesto: float
    avisos: list[str]
    meses: list[MesCuenta]
    filas: list[FilaCuenta]
    cuotas: list[CuotaCuenta]


class ResumenEstado(BaseModel):
    estado: EstadoCuenta
    personas: int
    diferencia: float


class CuentaCorrienteResponse(BaseModel):
    personas: list[PersonaCuenta]
    resumen: list[ResumenEstado]
    meses_sin_excel: list[str]


def _fmt(valor: int) -> str:
    return _pesos(Decimal(valor) / 100)


def _describir_cuota(clave: ClaveCuota) -> str:
    return f"cuota {_fmt_periodo(clave[1])} del préstamo #{clave[0]}"


def _describir_pago(p: Pago) -> str:
    return (
        f"{_fmt(p.centavos)} a la {_describir_cuota((p.idprestamo, p.haber_cuota))} "
        f"(lote #{p.idcobro}, haber {_fmt_periodo(p.haber_lote)})"
    )


def _detalle_vinculo(v: Vinculo) -> str:
    partes = ["Aplicada: " + " + ".join(_describir_pago(p) for p in v.pagos) + "."]
    if len(v.filas) > 1:
        partes.append(f"Son {len(v.filas)} filas que suman {_fmt(sum(f.centavos for f in v.filas))}.")
    if v.certeza == "ANTERIOR":
        partes.append("El pago es anterior a que Huarpes la rindiera: confirmar que sea el mismo.")
    if v.certeza == "TIPEO":
        partes.append("Los importes difieren en un dígito: parece un error de tipeo.")
    elif abs(v.falta) > UN_PESO:
        partes.append(f"Se aplicó {_fmt(abs(v.falta))} de {'más' if v.falta > 0 else 'menos'}.")
    return " ".join(partes)


class _Persona:
    """Junta el resultado del calculo con los datos que se muestran."""

    def __init__(
        self, dni: str, filas: dict[int, FilaRendida], cuotas: list[Cuota], pagos: list[Pago], cuenta: Cuenta
    ) -> None:
        self.dni, self.filas, self.cuotas, self.pagos, self.cuenta = dni, filas, cuotas, pagos, cuenta

    def _filas(self) -> list[FilaCuenta]:
        datos: dict[int, dict] = {}
        for v in self.cuenta.vinculos:
            for f in v.filas:
                datos[f.numero] = {
                    "situacion": "PAGADA",
                    "certeza": v.certeza,
                    "detalle": _detalle_vinculo(v),
                }
        for f, clave in self.cuenta.en_camino:
            datos[f.numero] = {
                "situacion": "EN_CSV",
                "detalle": f"Salió en un CSV para la {_describir_cuota(clave)}, pero todavía no figura en Oracle.",
            }
        for p in self.cuenta.propuestas:
            destino = " + ".join(f"{_fmt(monto)} a la {_describir_cuota(c)}" for c, monto in p.cuotas)
            for f in p.filas:
                if p.tipo == "RESTO":
                    datos[f.numero]["situacion"] = "PAGADA_EN_PARTE"
                    datos[f.numero]["detalle"] += f" Falta aplicar {destino}."
                else:
                    datos[f.numero] = {"situacion": "PROPUESTA", "detalle": f"Entraría: {destino}."}
                    if len(p.filas) > 1:
                        datos[f.numero]["detalle"] += f" Son {len(p.filas)} filas que juntas la completan."
                    elif p.tipo == "PARCIAL":
                        datos[f.numero]["detalle"] += " No alcanza a cubrirla."
                datos[f.numero]["propuesta"] = p.tipo
        for f in self.cuenta.filas_sin_cuota:
            datos[f.numero] = {
                "situacion": "SIN_CUOTA",
                "detalle": "No hay un pago que la explique ni una cuota impaga donde entre.",
            }
        return [
            FilaCuenta(
                archivo=o.archivo, fila_excel=o.fila_excel, fecha=o.fecha, importe=o.importe, **datos[n]
            )
            for n, o in sorted(self.filas.items(), key=lambda x: (x[1].fecha, x[0]))
        ]

    def _tipeo(self, pago: Pago) -> Optional[int]:
        rendidos = {centavos(f.importe) for f in self.filas.values()}
        importes = {c.clave: c.centavos for c in self.cuotas}
        return next((i for i in sorted(rendidos) if parece_tipeo(i, pago, importes)), None)

    def _cuotas(self) -> list[CuotaCuenta]:
        sueltos = {p.clave for p in self.cuenta.pagos_sin_fila}
        esperan = {p.clave for p in self.cuenta.pagos_esperan_excel}
        de_cuota: dict[ClaveCuota, list[PagoCuenta]] = defaultdict(list)
        for p in self.pagos:
            situacion: SituacionPago = "CON_FILA"
            detalle = ""
            if p.clave in esperan:
                situacion = "ESPERA_EXCEL"
                detalle = f"Falta el Excel de {_fmt_periodo(p.haber_lote)}."
            elif p.clave in sueltos:
                situacion = "SIN_FILA"
                detalle = "Ninguna fila de los Excel cargados lo explica."
                if tipeo := self._tipeo(p):
                    detalle += f" Se parece a {_fmt(tipeo)}: puede ser un error de tipeo."
            de_cuota[(p.idprestamo, p.haber_cuota)].append(
                PagoCuenta(
                    idcobro=p.idcobro, idcobroreg=p.idcobroreg, haber_lote=p.haber_lote,
                    recibido=p.recibido, importe=p.centavos / 100, situacion=situacion, detalle=detalle,
                )
            )
        propuesto: Counter[ClaveCuota] = Counter()
        for prop in self.cuenta.propuestas:
            for clave, monto in prop.cuotas:
                propuesto[clave] += monto
        return [
            CuotaCuenta(
                idprestamo=c.idprestamo, haber_cuota=c.haber, importe=c.centavos / 100,
                saldo=c.saldo / 100, pagos=de_cuota[c.clave], propuesto=propuesto[c.clave] / 100,
            )
            for c in sorted(self.cuotas, key=lambda c: c.clave)
            if c.saldo > 0 or c.clave in de_cuota
        ]

    def _meses(self, con_excel: set[str]) -> list[MesCuenta]:
        rendido: Counter[str] = Counter()
        aplicado: Counter[str] = Counter()
        for f in self.filas.values():
            rendido[f.fecha[:7]] += centavos(f.importe)
        for p in self.pagos:
            aplicado[_fmt_periodo(p.haber_lote)] += p.centavos
        return [
            MesCuenta(
                mes=m, rendido=rendido[m] / 100, aplicado=aplicado[m] / 100,
                sin_excel=m.replace("-", "") not in con_excel,
            )
            for m in sorted(rendido.keys() | aplicado.keys())
        ]

    def _avisos(self) -> list[str]:
        avisos = [
            f"La {_describir_cuota(clave)} tiene {_fmt(exceso)} pagados de más."
            for clave, exceso in cuotas_pagadas_de_mas(self.cuotas, self.pagos).items()
        ]
        avisos += [
            f"El pago de {_describir_pago(p)} se parece a {_fmt(t)}: puede ser un error de tipeo."
            for p in self.cuenta.pagos_sin_fila
            if (t := self._tipeo(p))
        ]
        avisos += [
            f"Se rindieron {_fmt(v.filas[0].centavos)} y se aplicaron {_describir_pago(v.pagos[0])}: "
            "puede ser un error de tipeo."
            for v in self.cuenta.vinculos
            if v.certeza == "TIPEO"
        ]
        if self.cuenta.pagos_sin_fila and self.cuenta.propuestas:
            avisos.append("No imputar lo propuesto sin revisar antes los pagos que no tienen fila.")
        return avisos

    def armar(self, con_excel: set[str]) -> PersonaCuenta:
        c = self.cuenta
        return PersonaCuenta(
            dni=self.dni,
            nombre=next((f.nombre for f in self.filas.values() if f.nombre), ""),
            estado=c.estado,
            rendido=c.rendido / 100,
            aplicado=c.aplicado / 100,
            diferencia=(c.rendido - c.aplicado) / 100,
            espera_excel=sum(p.centavos for p in c.pagos_esperan_excel) / 100,
            propuesto=sum(m for p in c.propuestas for _, m in p.cuotas) / 100,
            avisos=self._avisos(),
            meses=self._meses(con_excel),
            filas=self._filas(),
            cuotas=self._cuotas(),
        )


def _aplicar_historial(
    registros: list[CatalinasImputacion],
    originales: list[FilaRendida],
    filas: list[Fila],
    datos: DatosOracle,
    pagos: dict[ClavePago, Pago],
) -> dict[str, Fijas]:
    fijas: dict[str, Fijas] = defaultdict(Fijas)
    lotes = {lote.idcobro: lote for lote in datos.lotes}
    activos = [x for x in registros if x.origen != "DESCARTADA"]
    fila_de = {id(x): filas[i] for i, x in ubicar_en_filas(originales, activos).items()}
    libres = list(datos.cobros)
    for x in activos:
        cobro = _pago_de_registro(x, libres, lotes)
        if cobro is not None:
            libres.remove(cobro)
        pago = pagos.get((cobro.idcobro, cobro.idcobroreg)) if cobro is not None else None
        fila = fila_de.get(id(x))
        cuota = (x.idprestamo, x.haber_cuota or "")
        propias = fijas[x.dni]
        if pago is not None and fila is not None:
            propias.pagadas.append((fila, pago))
        elif pago is not None:
            propias.pagos_ajenos.add(pago.clave)
        elif fila is not None:
            propias.en_camino.append((fila, cuota))
        else:
            propias.cuotas_ajenas.add(cuota)
    for x in registros:
        if x.origen == "DESCARTADA" and x.idcobro is not None and x.idcobroreg is not None:
            for o, f in zip(originales, filas):
                if (o.dni, o.fecha[:7], f.centavos) == (x.dni, x.fecha[:7], x.importe_centavos):
                    fijas[x.dni].descartados.setdefault(f.numero, set()).add((x.idcobro, x.idcobroreg))
    return fijas


class CuentaCorrienteService:
    def __init__(
        self,
        cargar_filas: Callable[[], list[FilaRendida]],
        cargar_historial: Callable[[list[str]], list[CatalinasImputacion]],
        cargar_datos: Callable[[str, list[str]], DatosOracle] = cargar_datos_oracle,
    ) -> None:
        self._cargar_filas = cargar_filas
        self._cargar_historial = cargar_historial
        self._cargar_datos = cargar_datos

    def calcular(self) -> CuentaCorrienteResponse:
        originales = self._cargar_filas()
        if not originales:
            return CuentaCorrienteResponse(personas=[], resumen=[], meses_sin_excel=[])
        dnis = sorted({f.dni for f in originales})
        datos = self._cargar_datos(min(f.fecha for f in originales)[:7].replace("-", ""), dnis)
        return armar_cuentas(originales, datos, self._cargar_historial(dnis))


def armar_cuentas(
    originales: list[FilaRendida], datos: DatosOracle, registros: list[CatalinasImputacion]
) -> CuentaCorrienteResponse:
    filas = [Fila(n, f.fecha, centavos(f.importe)) for n, f in enumerate(originales)]
    lotes = {lote.idcobro: lote for lote in datos.lotes}
    pagos_de: dict[str, list[Pago]] = defaultdict(list)
    pagos: dict[ClavePago, Pago] = {}
    for c in datos.cobros:
        if c.idprestador != 68 or c.idestadocobro != 2 or c.idprestamo is None:
            continue
        lote = lotes[c.idcobro]
        pago = Pago(
            c.idcobro, c.idcobroreg, c.idprestamo, c.periodohaber_cuota or "", centavos(c.importe),
            lote.periodo_haber, lote.fecha_recepcion,
            datos.registros_por_lote.get(c.idcobro, 0) >= REGISTROS_LOTE_MASIVO,
        )
        pagos_de[c.dni].append(pago)
        pagos[pago.clave] = pago
    cuotas_de: dict[str, list[Cuota]] = defaultdict(list)
    for q in datos.cuotas:
        cuotas_de[q.dni].append(
            Cuota(q.idprestamo, q.periodohaber, centavos(q.importe_cuota), centavos(q.saldocuota))
        )
    filas_de: dict[str, dict[int, FilaRendida]] = defaultdict(dict)
    for n, f in enumerate(originales):
        filas_de[f.dni][n] = f

    con_excel = {f.mes for f in filas}
    fijas = _aplicar_historial(registros, originales, filas, datos, pagos)
    personas: list[PersonaCuenta] = []
    for dni, propias in filas_de.items():
        cuenta = armar_cuenta(
            [filas[n] for n in propias], pagos_de[dni], cuotas_de[dni],
            meses_con_excel=con_excel, fijas=fijas.get(dni),
        )
        personas.append(
            _Persona(dni, propias, cuotas_de[dni], pagos_de[dni], cuenta).armar(con_excel)
        )
    personas.sort(key=lambda p: (-abs(p.diferencia), p.nombre))

    resumen: dict[EstadoCuenta, list[float]] = defaultdict(list)
    for p in personas:
        resumen[p.estado].append(p.diferencia)
    return CuentaCorrienteResponse(
        personas=personas,
        resumen=[
            ResumenEstado(estado=e, personas=len(d), diferencia=round(sum(d), 2)) for e, d in resumen.items()
        ],
        meses_sin_excel=calcular_meses_sin_excel(originales, datos.lotes),
    )
