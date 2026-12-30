"""Cuenta corriente de una persona de Huarpes: lo que se rindio contra lo que se aplico.

Funciona como un rompecabezas. Lo que ya esta en Oracle y lo confirmado en el historial son piezas
fijas; el resto se arma de nuevo en cada corrida. Por eso, al cargar otro Excel, lo que era solo una
propuesta se acomoda solo, y lo ya imputado no se toca.

Es un calculo puro: no lee Oracle ni la base, y no imputa nada. Los importes van en centavos.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import Literal, Optional, TypeVar

# ANTERIOR: el pago se recibio antes de que la fila apareciera en un Excel.
# TIPEO: los importes difieren en un solo digito.
Certeza = Literal["HISTORIAL", "MISMO_MES", "DEDUCIDO", "PARTES", "FLEXIBLE", "ANTERIOR", "TIPEO"]
# RESTO: la fila ya se aplico en parte y falta la diferencia, en esa cuota o en otra.
TipoPropuesta = Literal["EXACTA", "PARTES", "FLEXIBLE", "PARCIAL", "RESTO"]
EstadoCuenta = Literal[
    "CIERRA",
    "A_CONFIRMAR",
    "CON_DIFERENCIA",
    "POR_IMPUTAR",
    "RENDIDO_SIN_CUOTA",
    "APLICADO_SIN_FILA",
    "REVISAR",
]

MAX_PARTES = 4
# Con muchas piezas sueltas las sumas coinciden de casualidad y ademas tardan.
MAX_PIEZAS_PARA_SUMAR = 24
UN_PESO = 100

ClavePago = tuple[int, int]
ClaveCuota = tuple[int, str]


@dataclass(frozen=True)
class Fila:
    numero: int  # identifica la fila dentro de la corrida
    fecha: str  # AAAA-MM-DD
    centavos: int

    @property
    def mes(self) -> str:
        return self.fecha[:4] + self.fecha[5:7]


@dataclass(frozen=True)
class Pago:
    idcobro: int
    idcobroreg: int
    idprestamo: int
    haber_cuota: str
    centavos: int
    haber_lote: str
    recibido: str  # AAAA-MM-DD
    masivo: bool  # rendicion mensual, no una imputacion por CSV

    @property
    def clave(self) -> ClavePago:
        return self.idcobro, self.idcobroreg


@dataclass(frozen=True)
class Cuota:
    idprestamo: int
    haber: str
    centavos: int
    saldo: int

    @property
    def clave(self) -> ClaveCuota:
        return self.idprestamo, self.haber


@dataclass
class Vinculo:
    """Filas y pagos que son la misma plata."""

    filas: list[Fila]
    pagos: list[Pago]
    certeza: Certeza

    @property
    def falta(self) -> int:
        """Aplicado menos rendido: positivo si la rendicion vino corta."""
        return sum(p.centavos for p in self.pagos) - sum(f.centavos for f in self.filas)


@dataclass
class Propuesta:
    """Filas sin imputar y la cuota impaga donde entrarian."""

    filas: list[Fila]
    cuotas: list[tuple[ClaveCuota, int]]  # cuota y centavos que se le aplicarian
    tipo: TipoPropuesta


@dataclass
class Cuenta:
    estado: EstadoCuenta
    rendido: int
    aplicado: int  # sin contar lo que espera el Excel de su mes
    vinculos: list[Vinculo]
    en_camino: list[tuple[Fila, ClaveCuota]]
    propuestas: list[Propuesta]
    filas_sin_cuota: list[Fila]
    pagos_sin_fila: list[Pago]
    pagos_esperan_excel: list[Pago]


@dataclass
class Fijas:
    """Lo que dice el historial para una persona."""

    pagadas: list[tuple[Fila, Pago]] = field(default_factory=list)
    en_camino: list[tuple[Fila, ClaveCuota]] = field(default_factory=list)
    # Pagos que una persona dijo que no son de esa fila.
    descartados: dict[int, set[ClavePago]] = field(default_factory=dict)
    # El historial los asigna a filas de un Excel que hoy no esta cargado.
    pagos_ajenos: set[ClavePago] = field(default_factory=set)
    cuotas_ajenas: set[ClaveCuota] = field(default_factory=set)


P = TypeVar("P", Fila, Pago)


def _buscar_suma(
    piezas: Sequence[P], objetivo: int, minimo: int = 2, maximo: int = MAX_PARTES
) -> Optional[list[P]]:
    """Primer grupo que suma el objetivo, con un centavo de redondeo por pieza."""
    candidatas = [x for x in piezas if x.centavos <= objetivo + maximo][:MAX_PIEZAS_PARA_SUMAR]
    for n in range(minimo, min(maximo, len(candidatas)) + 1):
        for grupo in combinations(candidatas, n):
            if abs(sum(x.centavos for x in grupo) - objetivo) <= n:
                return list(grupo)
    return None


def _difieren_en_un_digito(a: int, b: int) -> bool:
    """Un digito de mas, de menos o cambiado, o dos vecinos invertidos (65.327,55 y 6.532,55)."""
    x, y = sorted((str(a), str(b)), key=len)
    if x == y or len(x) < 5 or len(y) - len(x) > 1:
        return False
    i = next((n for n, (c, d) in enumerate(zip(x, y)) if c != d), len(x))
    if len(x) < len(y):
        return x[i:] == y[i + 1 :]
    return x[i + 1 :] == y[i + 1 :] or (x[i : i + 2] == y[i : i + 2][::-1] and x[i + 2 :] == y[i + 2 :])


def parece_tipeo(rendido: int, pago: Pago, cuotas: dict[ClaveCuota, int]) -> bool:
    """Si el pago es igual a la cuota esta bien cargado, aunque se parezca a lo que se rindio."""
    return pago.centavos != cuotas.get(
        (pago.idprestamo, pago.haber_cuota)
    ) and _difieren_en_un_digito(rendido, pago.centavos)


class _Armado:
    def __init__(
        self,
        filas: Iterable[Fila],
        pagos: Iterable[Pago],
        cuotas: Iterable[Cuota],
        fijas: Fijas,
        meses_con_excel: set[str],
        tolerancia_pct: float,
    ) -> None:
        self.filas = sorted(filas, key=lambda f: (f.fecha, f.numero))
        self.cuotas = sorted(cuotas, key=lambda c: (c.haber, c.idprestamo))
        self.importes = {c.clave: c.centavos for c in self.cuotas}
        self.fijas = fijas
        self.meses_con_excel = meses_con_excel
        self.tolerancia_pct = tolerancia_pct
        self.vinculos: list[Vinculo] = []
        self.propuestas: list[Propuesta] = []
        self.pagos = sorted(pagos, key=lambda p: (p.recibido, p.idcobro, p.idcobroreg))
        self.todos_los_pagos = list(self.pagos)

    # --- Piezas ---------------------------------------------------------------------------------

    def _puede(self, fila: Fila, pago: Pago, anteriores: bool = False) -> bool:
        """Un pago recibido antes de la rendicion es raro: se mira recien cuando no queda otra."""
        if pago.clave in self.fijas.descartados.get(fila.numero, ()):
            return False
        return anteriores or pago.haber_lote == fila.mes or pago.recibido >= fila.fecha

    def _vincular(self, filas: list[Fila], pagos: list[Pago], certeza: Certeza) -> None:
        self.vinculos.append(Vinculo(filas, pagos, certeza))
        for f in filas:
            self.filas.remove(f)
        for p in pagos:
            self.pagos.remove(p)

    # --- Filas contra pagos, de lo mas seguro a lo menos seguro ---------------------------------

    def _exactos(self, certeza: Certeza) -> None:
        for pago in list(self.pagos):
            fila = next(
                (
                    f
                    for f in self.filas
                    if abs(f.centavos - pago.centavos) <= 1
                    and self._puede(f, pago, certeza == "ANTERIOR")
                    and (certeza != "MISMO_MES" or f.mes == pago.haber_lote)
                ),
                None,
            )
            if fila is not None:
                self._vincular([fila], [pago], certeza)

    def _completar_vinculos(self) -> None:
        """El resto de una cuota que se habia imputado con una rendicion un poco mas chica."""
        for v in self.vinculos:
            if v.falta <= UN_PESO:
                continue
            posibles = [f for f in self.filas if all(self._puede(f, p) for p in v.pagos)]
            # El resto suele llegar despues de imputar: ahi no vale la fecha de recepcion.
            posibles += [f for f in self.filas if f not in posibles and f.fecha > v.filas[0].fecha]
            resto = _buscar_suma(posibles, v.falta, minimo=1, maximo=2)
            if resto:
                v.filas.extend(resto)
                for f in resto:
                    self.filas.remove(f)

    def _por_partes(self, anteriores: bool = False) -> None:
        def certeza(pares: list[tuple[Fila, Pago]]) -> Certeza:
            # Si una de las partes ya se habia rendido, que el resto llegue despues es lo esperable.
            return "PARTES" if any(self._puede(f, p) for f, p in pares) else "ANTERIOR"

        for pago in list(self.pagos):
            posibles = [f for f in self.filas if self._puede(f, pago, anteriores)]
            posibles.sort(key=lambda f: f.mes != pago.haber_lote)
            grupo = _buscar_suma(posibles, pago.centavos)
            if grupo:
                self._vincular(grupo, [pago], certeza([(f, pago) for f in grupo]))
        for fila in list(self.filas):
            posibles_pagos = [p for p in self.pagos if self._puede(fila, p, anteriores)]
            posibles_pagos.sort(key=lambda p: p.haber_lote != fila.mes)
            grupo_pagos = _buscar_suma(posibles_pagos, fila.centavos)
            if grupo_pagos:
                self._vincular([fila], grupo_pagos, certeza([(fila, p) for p in grupo_pagos]))
        # El mes cierra en total aunque los importes esten repartidos distinto.
        for mes in sorted({p.haber_lote for p in self.pagos}):
            filas = [f for f in self.filas if f.mes == mes]
            pagos = [p for p in self.pagos if p.haber_lote == mes]
            total = sum(p.centavos for p in pagos)
            if filas and abs(sum(f.centavos for f in filas) - total) <= len(filas) + len(pagos):
                self._vincular(filas, pagos, "PARTES")

    def _parecidos(self, certeza: Certeza) -> None:
        def coincide(f: Fila, p: Pago) -> bool:
            if certeza == "TIPEO":
                return parece_tipeo(f.centavos, p, self.importes)
            return self._dentro_del_margen(f.centavos, p.centavos)

        pares = [
            (f.mes != p.haber_lote, abs(f.centavos - p.centavos), f.fecha, p.recibido, f.numero, p.clave, f, p)
            for f in self.filas
            for p in self.pagos
            if self._puede(f, p, certeza != "FLEXIBLE") and coincide(f, p)
        ]
        for *_, fila, pago in sorted(pares, key=lambda x: x[:6]):
            if fila in self.filas and pago in self.pagos:
                self._vincular([fila], [pago], certeza)

    def _dentro_del_margen(self, importe: int, referencia: int) -> bool:
        return abs(importe - referencia) <= referencia * self.tolerancia_pct / 100

    # --- Filas sueltas contra cuotas impagas, siempre desde la mas vieja ------------------------

    def _proponer(self) -> None:
        reservadas = {clave for _, clave in self.fijas.en_camino} | self.fijas.cuotas_ajenas
        saldos = {c.clave: c.saldo for c in self.cuotas if c.saldo > 0 and c.clave not in reservadas}

        def agregar(filas: list[Fila], destino: list[tuple[ClaveCuota, int]], tipo: TipoPropuesta) -> None:
            self.propuestas.append(Propuesta(filas, destino, tipo))
            for f in filas:
                self.filas.remove(f)

        # Una fila que junta lo ya pagado con una cuota impaga exacta.
        for fila in list(self.filas):
            for pago in list(self.pagos):
                resto = fila.centavos - pago.centavos
                clave = next((k for k, s in saldos.items() if resto > 0 and abs(s - resto) <= 1), None)
                if clave and self._puede(fila, pago):
                    self._vincular([fila], [pago], "PARTES")
                    self.propuestas.append(Propuesta([fila], [(clave, saldos.pop(clave))], "RESTO"))
                    break
        for v in self.vinculos:
            for p in v.pagos:
                clave = (p.idprestamo, p.haber_cuota)
                ya_propuesta = any(x.filas[0] in v.filas for x in self.propuestas)
                if -v.falta > UN_PESO and clave in saldos and not ya_propuesta:
                    resto = min(-v.falta, saldos.pop(clave))
                    self.propuestas.append(Propuesta(v.filas, [(clave, resto)], "RESTO"))
                    break
        for fila in list(self.filas):
            clave = next((k for k, s in saldos.items() if abs(s - fila.centavos) <= 1), None)
            if clave:
                agregar([fila], [(clave, saldos.pop(clave))], "EXACTA")
        for clave, saldo in list(saldos.items()):
            grupo = _buscar_suma(self.filas, saldo)
            if grupo:
                agregar(grupo, [(clave, saldos.pop(clave))], "PARTES")
        for fila in list(self.filas):
            clave = next(
                (k for k, s in saldos.items() if self._dentro_del_margen(fila.centavos, s)), None
            )
            if clave:
                agregar([fila], [(clave, saldos.pop(clave))], "FLEXIBLE")
        # Lo que queda cubre una parte de la cuota mas vieja donde entra; otra fila puede completarla.
        for fila in list(self.filas):
            clave = next((k for k, s in saldos.items() if s > fila.centavos), None)
            if clave:
                saldos[clave] -= fila.centavos
                agregar([fila], [(clave, fila.centavos)], "PARCIAL")

    # --- Resultado ------------------------------------------------------------------------------

    def armar(self) -> Cuenta:
        rendido = sum(f.centavos for f in self.filas)
        for fila, pago in self.fijas.pagadas:
            self._vincular([fila], [pago], "HISTORIAL")
        for fila, _ in self.fijas.en_camino:
            self.filas.remove(fila)
        # El cobro mensual de un mes sin Excel es de filas que todavia no se vieron: no explica otras.
        esperan = [
            p
            for p in self.pagos
            if p.clave in self.fijas.pagos_ajenos
            or (p.masivo and p.haber_lote not in self.meses_con_excel)
        ]
        for p in esperan:
            self.pagos.remove(p)

        self._exactos("MISMO_MES")
        self._completar_vinculos()
        self._exactos("DEDUCIDO")
        self._por_partes()
        self._exactos("ANTERIOR")
        self._por_partes(anteriores=True)
        self._parecidos("FLEXIBLE")
        self._parecidos("ANTERIOR")
        self._parecidos("TIPEO")
        self._completar_vinculos()
        self._proponer()

        return Cuenta(
            estado=self._estado(),
            rendido=rendido,
            aplicado=sum(p.centavos for p in self.todos_los_pagos) - sum(p.centavos for p in esperan),
            vinculos=self.vinculos,
            en_camino=self.fijas.en_camino,
            propuestas=self.propuestas,
            filas_sin_cuota=self.filas,
            pagos_sin_fila=self.pagos,
            pagos_esperan_excel=esperan,
        )

    def _estado(self) -> EstadoCuenta:
        if self.pagos:
            return "REVISAR" if self.filas or self.propuestas else "APLICADO_SIN_FILA"
        if self.filas:
            return "RENDIDO_SIN_CUOTA"
        if self.propuestas or self.fijas.en_camino:
            return "POR_IMPUTAR"
        if any(abs(v.falta) > UN_PESO for v in self.vinculos):
            return "CON_DIFERENCIA"
        return "A_CONFIRMAR" if any(v.certeza == "ANTERIOR" for v in self.vinculos) else "CIERRA"


def armar_cuenta(
    filas: Iterable[Fila],
    pagos: Iterable[Pago],
    cuotas: Iterable[Cuota],
    *,
    meses_con_excel: set[str],
    fijas: Optional[Fijas] = None,
    tolerancia_pct: float = 5.0,
) -> Cuenta:
    return _Armado(filas, pagos, cuotas, fijas or Fijas(), meses_con_excel, tolerancia_pct).armar()


def cuotas_pagadas_de_mas(cuotas: Iterable[Cuota], pagos: Iterable[Pago]) -> dict[ClaveCuota, int]:
    """Centavos aplicados por encima del importe de la cuota."""
    por_cuota: dict[ClaveCuota, int] = defaultdict(int)
    for p in pagos:
        por_cuota[(p.idprestamo, p.haber_cuota)] += p.centavos
    return {
        c.clave: por_cuota[c.clave] - c.centavos
        for c in cuotas
        if por_cuota[c.clave] - c.centavos > UN_PESO
    }
