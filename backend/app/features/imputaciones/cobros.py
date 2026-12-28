"""Vincula los cobros que CoopYa no tiene presentados con una persona y una cuota social."""

from collections import defaultdict
from typing import Literal

from pydantic import BaseModel

from app.features.imputaciones import repository
from app.features.imputaciones.historial import clave, clave_completado
from app.features.imputaciones.icbc import Registro
from app.features.imputaciones.service import Bloque

EstadoCobro = Literal["PARA_IMPUTAR", "EN_ESPERA", "SEGUNDO_COBRO", "OTRA_LISTA", "REVISAR", "IMPUTADO"]


# Presentaciones que el sector anuló pero siguen abiertas en CoopYa.
# 10991: error de fecha, la reemplazó la 10992 (documento «listado 10992», 03/11/2026).
LISTAS_ANULADAS = frozenset({10991})


class CobroManual(BaseModel):
    clave: str
    estado: EstadoCobro
    motivo: str
    lista_banco: int
    referencia: str
    id_persona_banco: int
    cbu: str
    vencimiento: str
    importe_centavos: int
    identificado_por: Literal["LISTA", "CBU_COOPYA", "PLANILLA"] | None = None
    id_persona: int | None = None
    documento: str = ""
    nombre: str = ""
    id_cuota: int | None = None
    haber: str | None = None
    repetido_con: str = ""


def _mes_anterior(vencimiento: str) -> str:
    """El banco cobra un haber al mes siguiente: lo que vence en noviembre es de octubre."""
    anio, mes = int(vencimiento[:4]), int(vencimiento[4:6])
    return f"{anio - 1}-12" if mes == 1 else f"{anio}-{mes - 1:02d}"


def _identificar(cobro: CobroManual, por_cbu: dict, planilla: dict, por_documento: dict) -> None:
    """Define la persona: manda CoopYa, y la planilla sólo cuando CoopYa no conoce el CBU."""
    personas = por_cbu.get(cobro.cbu, set())
    origen = "CBU_COOPYA"
    if len(personas) > 1:
        cobro.motivo = f"El CBU figura en {len(personas)} personas de CoopYa."
        return
    if not personas:
        documentos = planilla.get(cobro.cbu, set())
        if not documentos:
            cobro.motivo = ("El CBU no está en CoopYa ni en la planilla." if planilla
                            else "El CBU no está en CoopYa. Agregá la planilla de cuotas sociales para buscarlo.")
            return
        personas = set().union(*(por_documento.get(d, set()) for d in documentos))
        origen = "PLANILLA"
        if len(documentos) > 1 or len(personas) != 1:
            cobro.motivo = ("El documento de la planilla no está en CoopYa." if not personas
                            else "La planilla no permite definir una única persona.")
            return
    cobro.id_persona = next(iter(personas))
    cobro.identificado_por = origen


def candidatos(bloques: list[Bloque]) -> list[tuple[Registro, Registro, bool]]:
    """Cobros que podrían ir a mano: como vinieron, con el número de CoopYa y si la lista ya está respondida."""
    return [(o, r, b.control.estado == "YA_RESPONDIDA")
            for b in bloques if b.control.estado in ("NO_ESTA", "YA_RESPONDIDA")
            for o, r in zip(b.original.registros, b.lista.registros, strict=True)
            if o.resultado == "OK" and not o.reversion]


def planificar(bloques: list[Bloque], planilla: dict[str, set[str]], imputadas: set[str]) -> list[CobroManual]:
    """Propone un destino para cada cobro que no se puede imputar por lista. No escribe nada.

    Son los que no tienen presentación y los que el banco respondió después de que los
    completamos como no procesados. `imputadas` son las claves vigentes del historial.
    """
    cobrados: dict[tuple, list[Registro]] = defaultdict(list)
    for bloque in bloques:
        for r in bloque.original.registros:
            if r.resultado == "OK" and not r.reversion:
                cobrados[r.cbu, r.importe_centavos].append(r)

    cobros = []
    tardios: dict[str, Registro] = {}
    for r, en_coopya, respondida in sorted(candidatos(bloques), key=lambda c: (c[0].vencimiento, c[0].referencia)):
        if respondida:
            if clave_completado(en_coopya) not in imputadas:
                continue
            tardios[clave(r)] = en_coopya
        otros = sorted({f"{o.lista} ({o.vencimiento[6:]}/{o.vencimiento[4:6]})"
                        for o in cobrados[r.cbu, r.importe_centavos] if o is not r})
        cobros.append(CobroManual(
            clave=clave(r), estado="REVISAR", motivo="", lista_banco=r.lista, referencia=r.referencia,
            id_persona_banco=r.id_persona, cbu=r.cbu, vencimiento=r.vencimiento,
            importe_centavos=r.importe_centavos, repetido_con=", ".join(otros)[:200],
        ))

    sueltos = [c for c in cobros if c.clave not in tardios]
    por_cbu = repository.personas_por_cbu(sorted({c.cbu for c in sueltos}))
    documentos = sorted({d for c in sueltos if not por_cbu.get(c.cbu) for d in planilla.get(c.cbu, ())})
    por_documento = repository.personas_por_documento(documentos)
    for cobro in sueltos:
        _identificar(cobro, por_cbu, planilla, por_documento)
    for cobro in cobros:
        if cobro.clave in tardios:
            cobro.id_persona, cobro.identificado_por = tardios[cobro.clave].id_persona, "LISTA"
    personas = sorted({c.id_persona for c in cobros if c.id_persona})
    datos = repository.nombres(personas)
    cuotas = repository.cuotas_sociales(personas)

    # Lo que ya respondió el banco con su propio número no puede ser también este cobro.
    respondidos = {(b.control.numero, r.cbu) for b in bloques if b.control.estado != "NO_ESTA" for r in b.lista.registros}
    pendientes = repository.pendientes_por_cbu(sorted({c.vencimiento for c in sueltos}), {c.cbu for c in sueltos},
                                               bloques[0].original.cuit if bloques else "")

    de_lista = {n: repository.cuotas_de_lista(n) for n in sorted({r.lista for r in tardios.values()})}
    usadas: set[int] = set()
    # Los tardíos van primero: su cuota es una sola y no la puede tomar otro cobro.
    for cobro in sorted(cobros, key=lambda c: c.clave not in tardios):
        listas = [n for n in sorted(pendientes.get((cobro.cbu, cobro.vencimiento, cobro.importe_centavos), ()))
                  if n not in LISTAS_ANULADAS and (n, cobro.cbu) not in respondidos]
        if cobro.id_persona:
            cobro.documento, cobro.nombre = datos.get(cobro.id_persona, ("", ""))
        if cobro.clave in imputadas:
            cobro.estado, cobro.motivo = "IMPUTADO", "Ya figura en el historial."
        elif cobro.clave in tardios:
            r = tardios[cobro.clave]
            _pagar_la_de_su_lista(cobro, de_lista[r.lista].get((r.referencia, r.id_persona), []), usadas)
        elif listas:
            cobro.estado = "OTRA_LISTA"
            cobro.motivo = (f"CoopYa tiene presentado este CBU, importe y vencimiento en la lista {', '.join(map(str, listas))}, "
                            "sin respuesta. Hay que definir si es el mismo cobro.")
        elif cobro.id_persona:
            _elegir_cuota(cobro, cuotas.get(cobro.id_persona, []), usadas)
    return cobros


def _pagar_la_de_su_lista(cobro: CobroManual, cuotas: list[repository.Cuota], usadas: set[int]) -> None:
    """El banco respondió después de que completamos la lista: se paga la misma cuota que se estaba cobrando."""
    aviso = "El banco lo respondió después de que la lista se completó como no procesado."
    if len(cuotas) != 1 or cuotas[0].importe_centavos != cobro.importe_centavos or cuotas[0].estado == "INACTIVA":
        cobro.motivo = f"{aviso} No se puede definir qué cuota paga."
        return
    cuota = cuotas[0]
    cobro.haber = cuota.haber
    if cuota.estado in ("PAGADA", "PARCIAL"):
        cobro.estado, cobro.motivo = "SEGUNDO_COBRO", f"{aviso} La cuota ya tiene un cobro. Lo resuelve administración."
        return
    usadas.add(cuota.id)
    cobro.id_cuota = cuota.id
    if cuota.estado == "EN_PROCESO":
        cobro.estado = "EN_ESPERA"
        cobro.motivo = f"{aviso} La cuota también está presentada en otra lista sin respuesta. Imputá primero las listas."
    else:
        cobro.estado, cobro.motivo = "PARA_IMPUTAR", f"{aviso} Paga la misma cuota."


def _elegir_cuota(cobro: CobroManual, cuotas: list[repository.Cuota], usadas: set[int]) -> None:
    """Elige la cuota impaga más nueva del mismo importe, sin pasarse del haber que se estaba cobrando."""
    tope = _mes_anterior(cobro.vencimiento)
    cuota = next((c for c in cuotas if c.importe_centavos == cobro.importe_centavos
                  and c.haber <= tope and c.id not in usadas), None)
    if cuota is None:
        if cobro.repetido_con:
            cobro.estado = "SEGUNDO_COBRO"
            cobro.motivo = "No queda una cuota impaga de este importe. Lo resuelve administración."
        else:
            cobro.motivo = "No hay una cuota impaga del mismo importe."
        return
    usadas.add(cuota.id)
    cobro.id_cuota, cobro.haber = cuota.id, cuota.haber
    if cuota.estado == "EN_PROCESO":
        cobro.estado = "EN_ESPERA"
        cobro.motivo = "La cuota está presentada en otra lista sin respuesta. Imputá primero las listas."
    else:
        cobro.estado = "PARA_IMPUTAR"
        cobro.motivo = "Coincide la persona y hay una cuota impaga del mismo importe."
