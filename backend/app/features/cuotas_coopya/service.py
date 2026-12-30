"""Cuotas de CoopYa por haber, con el resultado de su cobro."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
import io
import logging
from typing import Literal, Self

from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator
import pyodbc
import xlsxwriter

from app.features.imputaciones.icbc import MOTIVOS
from app.features.presentaciones_reporte.repository import cursor_coopya

logger = logging.getLogger(__name__)

Estado = Literal["COBRADO", "PARCIAL", "RECHAZADO", "REVERTIDO", "ESPERANDO", "SIN_PRESENTAR", "INACTIVA"]
ESTADOS: dict[Estado, str] = {
    "COBRADO": "Cobrado",
    "PARCIAL": "Cobrado parcial",
    "RECHAZADO": "Rechazado",
    "REVERTIDO": "Revertido",
    "ESPERANDO": "Esperando respuesta",
    "SIN_PRESENTAR": "Sin presentar",
    "INACTIVA": "Inactiva",
}
MAX_MESES = 12
POR_PAGINA = 50
# Cobros que registra Imputación cuando el débito ICBC no puede entrar por su lista.
MARCA_COBRO_ICBC = "[origen: DEBITO ICBC]"
# En estos haberes se cambió el valor de cuotas que se habían presentado por $5.500.
HABERES_CON_VALOR_CAMBIADO = ("2026-10", "2026-11", "2026-12")
VALOR_PRESENTADO = 550_000

SQL_CUOTAS = """
SELECT c.Id, c.IdPersona, p.Apellido, p.Nombre, p.NumeroDoc, c.Periodo, c.Estado, c.ImporteReferencia
FROM dbo.PersonaCuotaSocial c
JOIN dbo.Personas p ON p.Id = c.IdPersona
WHERE c.Periodo >= ? AND c.Periodo < ?
"""
SQL_SOLO_PRESENTADAS = """
  AND EXISTS (SELECT 1 FROM dbo.CuentaCorrienteDesglose g WHERE g.ProductoCuota = 'CS' AND g.IdCuota = c.Id)
"""
# El importe sale del desglose: un mismo débito puede juntar la cuota social con un préstamo.
SQL_MOVIMIENTOS = """
SELECT c.Id, pr.Id, pr.Banco, pr.Resultado, pr.TipoMovimiento, pr.IdMovimientoOrigen, pr.Motivo,
       g.ImportePresentado, pr.FechaImpacto, a.ReferenciaDeb,
       LTRIM(RTRIM(d.Det_Bloque1CBU)) + LTRIM(RTRIM(d.Det_Bloque2CBU))
FROM dbo.PersonaCuotaSocial c
JOIN dbo.CuentaCorrienteDesglose g ON g.ProductoCuota = 'CS' AND g.IdCuota = c.Id
JOIN dbo.PersonasRepositorio pr ON pr.Id = g.IdMovimiento
LEFT JOIN dbo.PresentacionIcbcAuditoriaDetalle d ON pr.Banco = 'ICBC' AND d.Id = pr.PresentacionId_Det
LEFT JOIN dbo.PresentacionIcbcAuditoria a ON a.Id = d.IdAuditoria
WHERE c.Periodo >= ? AND c.Periodo < ?
"""
SQL_CBU = "SELECT IdPersona, LTRIM(RTRIM(Valor)) FROM dbo.MediosDePago WHERE Tipo = 2 ORDER BY Predeterminado, Id"


class FiltrosCuotas(BaseModel):
    servicios: list[Literal["CUOTA_SOCIAL"]] = Field(min_length=1)
    bancos: list[Literal["ICBC"]] = Field(min_length=1)
    estados: list[Estado] = Field(min_length=1)
    haber_desde: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
    haber_hasta: str = Field(pattern=r"^20[0-9]{2}-(0[1-9]|1[0-2])$")
    buscar: str = Field(default="", max_length=80)

    @model_validator(mode="after")
    def validar_rango(self) -> Self:
        """Comprueba el orden y el largo del rango de haberes."""
        meses = _numero_de_mes(self.haber_hasta) - _numero_de_mes(self.haber_desde) + 1
        if meses < 1:
            raise ValueError("El haber desde debe ser anterior o igual al haber hasta.")
        if meses > MAX_MESES:
            raise ValueError(f"Elegí como máximo {MAX_MESES} haberes.")
        return self


class ConsultaCuotas(FiltrosCuotas):
    pagina: int = Field(default=1, ge=1)


class FilaCuota(BaseModel):
    id_persona: int
    apellido: str
    nombre: str
    documento: str
    haber: str
    estado: Estado
    importe_centavos: int
    cobrado_centavos: int
    cbu: str
    lista: int | None
    vencimiento: date | None
    motivo: str
    envios: int
    sin_responder: int


class TotalEstado(BaseModel):
    estado: Estado
    cuotas: int
    importe_centavos: int
    cobrado_centavos: int


class PaginaCuotas(BaseModel):
    filas: list[FilaCuota]
    total: int
    pagina: int
    paginas: int
    totales: list[TotalEstado]


@dataclass(frozen=True)
class Cuota:
    id: int
    id_persona: int
    apellido: str
    nombre: str
    documento: str
    haber: str
    estado: str
    importe_centavos: int


@dataclass(frozen=True)
class Movimiento:
    id: int
    banco: str
    resultado: str
    tipo: str
    origen: int | None
    motivo: str
    importe_centavos: int
    fecha: date | None
    lista: int | None
    cbu: str

    @property
    def cobrado(self) -> bool:
        return self.resultado in ("OK", "0")


def _numero_de_mes(haber: str) -> int:
    return int(haber[:4]) * 12 + int(haber[5:]) - 1


def _primer_dia(numero_de_mes: int) -> date:
    return date(numero_de_mes // 12, numero_de_mes % 12 + 1, 1)


def _centavos(valor: Decimal | float | None) -> int:
    return round(Decimal(str(valor or 0)) * 100)


def armar_fila(cuota: Cuota, movimientos: list[Movimiento], bancos: Iterable[str], cbu: str = "") -> FilaCuota | None:
    """Resume una cuota en una fila. Devuelve None si sólo se presentó por otros bancos."""
    revertidos = {m.origen for m in movimientos if m.tipo == "AJUSTE_POSITIVO"}
    movimientos = [m for m in movimientos if m.tipo != "AJUSTE_POSITIVO"]
    propios = [m for m in movimientos if m.banco in bancos or ("ICBC" in bancos and MARCA_COBRO_ICBC in m.motivo)]
    if movimientos and not propios:
        return None

    envios = [m for m in propios if m.banco in bancos]
    cobros = [m for m in movimientos if m.cobrado and m.id not in revertidos]
    cobrado = sum(m.importe_centavos for m in cobros)
    importe = cuota.importe_centavos
    estado: Estado
    if cobros or cuota.estado == "PAGADA":
        elegidos = cobros
        cobrado = cobrado or importe
        if cuota.haber in HABERES_CON_VALOR_CAMBIADO and cobrado == VALOR_PRESENTADO:
            importe = cobrado
        estado = "COBRADO" if cuota.estado == "PAGADA" or cobrado >= importe else "PARCIAL"
    elif cuota.estado == "INACTIVA":
        estado, elegidos = "INACTIVA", envios
    elif elegidos := [m for m in propios if m.id in revertidos]:
        estado = "REVERTIDO"
    elif elegidos := [m for m in envios if m.resultado]:
        estado = "RECHAZADO"
    elif envios:
        estado, elegidos = "ESPERANDO", envios
    else:
        estado, elegidos = "SIN_PRESENTAR", []

    elegido = max(elegidos, key=lambda m: (m.fecha or date.min, m.id), default=None)
    if elegido and estado not in ("COBRADO", "PARCIAL"):
        importe = elegido.importe_centavos or importe
    motivo = ""
    if elegido and estado == "RECHAZADO":
        motivo = f"{elegido.resultado} · {MOTIVOS.get(elegido.resultado, 'Código no informado en el instructivo')}"
    elif estado == "REVERTIDO":
        motivo = "El banco devolvió el cobro"
    elif elegido and elegido.banco == "MANUAL":
        motivo = "Cobro manual"
    return FilaCuota(
        id_persona=cuota.id_persona, apellido=cuota.apellido, nombre=cuota.nombre, documento=cuota.documento,
        haber=cuota.haber, estado=estado, importe_centavos=importe, cobrado_centavos=cobrado,
        cbu=(elegido.cbu if elegido else "") or next((m.cbu for m in reversed(envios) if m.cbu), "") or cbu,
        lista=elegido.lista if elegido else None, vencimiento=elegido.fecha if elegido else None, motivo=motivo,
        envios=len(envios), sin_responder=sum(not m.resultado for m in envios),
    )


def _texto(valor) -> str:
    return str(valor or "").strip()


def listar_cuotas(filtros: FiltrosCuotas) -> list[FilaCuota]:
    """Lee CoopYa y devuelve una fila por cuota, ya filtrada y ordenada por persona."""
    desde = _primer_dia(_numero_de_mes(filtros.haber_desde))
    hasta = _primer_dia(_numero_de_mes(filtros.haber_hasta) + 1)
    todas = not {"SIN_PRESENTAR", "INACTIVA"}.isdisjoint(filtros.estados)
    movimientos: dict[int, list[Movimiento]] = defaultdict(list)
    try:
        with cursor_coopya() as cursor:
            cursor.execute(SQL_MOVIMIENTOS, desde, hasta)
            for cuota, id_, banco, resultado, tipo, origen, motivo, importe, fecha, lista, cbu in cursor.fetchall():
                movimientos[cuota].append(Movimiento(
                    id_, _texto(banco), _texto(resultado), _texto(tipo), origen, _texto(motivo), _centavos(importe),
                    fecha.date() if fecha else None, lista, _texto(cbu)))
            cursor.execute(SQL_CUOTAS + ("" if todas else SQL_SOLO_PRESENTADAS), desde, hasta)
            cuotas = [Cuota(id_, persona, _texto(apellido), _texto(nombre), _texto(documento), f"{periodo:%Y-%m}",
                            _texto(estado), _centavos(importe))
                      for id_, persona, apellido, nombre, documento, periodo, estado, importe in cursor.fetchall()]
            cbus = {persona: _texto(valor) for persona, valor in cursor.execute(SQL_CBU).fetchall()} if todas else {}
    except (pyodbc.Error, RuntimeError) as exc:
        logger.exception("No se pudieron consultar las cuotas de CoopYa.")
        raise HTTPException(503, "No se pudieron consultar las cuotas en CoopYa. Probá de nuevo en unos minutos.") from exc

    palabras = filtros.buscar.casefold().split()
    filas = []
    for cuota in cuotas:
        if palabras:
            datos = f"{cuota.id_persona} {cuota.documento} {cuota.apellido} {cuota.nombre}".casefold()
            if not all(p in datos for p in palabras):
                continue
        fila = armar_fila(cuota, movimientos.get(cuota.id, []), filtros.bancos, cbus.get(cuota.id_persona, ""))
        if fila and fila.estado in filtros.estados:
            filas.append(fila)
    return sorted(filas, key=lambda f: (f.apellido.casefold(), f.nombre.casefold(), f.id_persona, f.haber))


def totalizar(filas: list[FilaCuota]) -> list[TotalEstado]:
    """Suma cuotas e importes por estado, en el orden en que se muestran."""
    totales = {e: TotalEstado(estado=e, cuotas=0, importe_centavos=0, cobrado_centavos=0) for e in ESTADOS}
    for fila in filas:
        total = totales[fila.estado]
        total.cuotas += 1
        total.importe_centavos += fila.importe_centavos
        total.cobrado_centavos += fila.cobrado_centavos
    return [t for t in totales.values() if t.cuotas]


def paginar(consulta: ConsultaCuotas) -> PaginaCuotas:
    """Devuelve una página del reporte y los totales de todo lo filtrado."""
    filas = listar_cuotas(consulta)
    paginas = max(1, -(-len(filas) // POR_PAGINA))
    pagina = min(consulta.pagina, paginas)
    return PaginaCuotas(filas=filas[(pagina - 1) * POR_PAGINA:pagina * POR_PAGINA], total=len(filas), pagina=pagina,
                        paginas=paginas, totales=totalizar(filas))


def crear_excel(filtros: FiltrosCuotas) -> bytes:
    """Arma el Excel con todas las filas filtradas y una hoja de totales."""
    filas = listar_cuotas(filtros)
    salida = io.BytesIO()
    with xlsxwriter.Workbook(salida, {"constant_memory": True}) as libro:
        titulo = libro.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1E3A8A", "text_wrap": True,
                                   "valign": "vcenter"})
        pesos = libro.add_format({"num_format": '"$" #,##0.00'})
        fecha = libro.add_format({"num_format": "dd/mm/yyyy"})
        hoja = libro.add_worksheet("Cuotas")
        columnas = [("ID persona", 12), ("Apellido", 24), ("Nombre", 28), ("DNI", 12), ("Haber", 10), ("Estado", 20),
                    ("Importe", 14), ("Cobrado", 14), ("CBU", 26), ("Lista", 10), ("Vencimiento", 13),
                    ("Motivo", 42), ("Envíos", 9), ("Envíos sin responder", 13)]
        for i, (nombre, ancho) in enumerate(columnas):
            hoja.set_column(i, i, ancho)
            hoja.write_string(0, i, nombre, titulo)
        hoja.freeze_panes(1, 0)
        hoja.autofilter(0, 0, max(1, len(filas)), len(columnas) - 1)
        for n, f in enumerate(filas, start=1):
            hoja.write_number(n, 0, f.id_persona)
            # Como texto: el CBU no pierde dígitos y un nombre nunca se toma como fórmula.
            for i, texto in ((1, f.apellido), (2, f.nombre), (3, f.documento), (4, f"{f.haber[5:]}/{f.haber[:4]}"),
                             (5, ESTADOS[f.estado])):
                hoja.write_string(n, i, texto)
            hoja.write_number(n, 6, f.importe_centavos / 100, pesos)
            hoja.write_number(n, 7, f.cobrado_centavos / 100, pesos)
            hoja.write_string(n, 8, f.cbu)
            if f.lista is not None:
                hoja.write_number(n, 9, f.lista)
            if f.vencimiento:
                hoja.write_datetime(n, 10, f.vencimiento, fecha)
            hoja.write_string(n, 11, f.motivo)
            hoja.write_number(n, 12, f.envios)
            hoja.write_number(n, 13, f.sin_responder)
        resumen = libro.add_worksheet("Totales")
        resumen.set_column(0, 3, 20)
        for i, nombre in enumerate(("Estado", "Cuotas", "Importe", "Cobrado")):
            resumen.write_string(0, i, nombre, titulo)
        for n, t in enumerate(totalizar(filas), start=1):
            resumen.write_string(n, 0, ESTADOS[t.estado])
            resumen.write_number(n, 1, t.cuotas)
            resumen.write_number(n, 2, t.importe_centavos / 100, pesos)
            resumen.write_number(n, 3, t.cobrado_centavos / 100, pesos)
    return salida.getvalue()
