"""Prestadores de los servicios presentados en CoopYa, y cómo se identificó cada uno."""

from collections import defaultdict
from itertools import batched
from typing import Literal, NamedTuple

from app.features.presentaciones_reporte.repository import AUDITORIAS, Canal, cursor_coopya
from app.integrations.oracle_client import oracle_client


Lista = tuple[Canal, int]
# cuotas: por el préstamo de cada cuota. personas: deducido de los préstamos de quienes integran la lista.
Origen = Literal["cuotas", "personas", "solo_cuota_social"]


class PrestadoresLista(NamedTuple):
    origen: Origen
    prestadores: dict[int, str]


def prestador_comun(personas: set[int | None], por_persona: dict[int, dict[int, str]]) -> dict[int, str]:
    """Devuelve el prestador si es el único que comparten todas las personas de la lista."""
    if len(personas) < 2:  # Una sola persona no alcanza para deducirlo.
        return {}
    comunes = set.intersection(*(set(por_persona.get(persona, {})) for persona in personas))
    if len(comunes) != 1:
        return {}
    codigo = comunes.pop()
    return {codigo: por_persona[next(iter(personas))][codigo]}


def personas_sin_detalle(cursor) -> dict[Lista, set[int | None]]:
    """Personas de las listas de servicios cuyas cuotas CoopYa no guardó en el desglose."""
    bloques = []
    for canal, auditoria in AUDITORIAS.items():
        persona, union = "a.IdPersona", ""
        if auditoria.tabla_detalle:
            persona = "d.IdPersona"
            union = f"JOIN dbo.{auditoria.tabla_detalle} d ON d.IdAuditoria = a.Id"
        bloques.append(f"""
            SELECT DISTINCT '{canal}' AS Canal, a.NroArchivo, {persona} AS IdPersona
            FROM dbo.{auditoria.tabla} a {union}
            WHERE a.TipoImporte IN ('Servicio', 'Asistodo', 'Servicio+Asistodo')
              AND NOT EXISTS (SELECT 1 FROM dbo.CuentaCorrienteDesglose g
                              WHERE g.Banco = '{canal}' AND g.NroArchivo = a.NroArchivo)
        """)
    cursor.execute(" UNION ALL ".join(bloques))
    personas = defaultdict(set)
    for canal, numero, persona in cursor.fetchall():
        personas[canal, numero].add(persona)
    return dict(personas)


def listas_solo_cuota_social(cursor) -> set[Lista]:
    """Listas generadas para cuota social y servicios que al final no llevaron ningún servicio."""
    cursor.execute(" UNION ".join(f"""
        SELECT '{canal}', a.NroArchivo
        FROM (SELECT DISTINCT NroArchivo FROM dbo.{auditoria.tabla}
              WHERE TipoImporte LIKE 'CuotaSocial+%') a
        WHERE EXISTS (SELECT 1 FROM dbo.CuentaCorrienteDesglose g
                      WHERE g.Banco = '{canal}' AND g.NroArchivo = a.NroArchivo)
          AND NOT EXISTS (SELECT 1 FROM dbo.CuentaCorrienteDesglose g
                          WHERE g.Banco = '{canal}' AND g.NroArchivo = a.NroArchivo
                            AND g.Concepto NOT IN ('CUOTA_SOCIAL', 'MORA_CUOTA_SOCIAL'))
    """ for canal, auditoria in AUDITORIAS.items()))
    return {(canal, numero) for canal, numero in cursor.fetchall()}


def prestadores_de_personas(ids: set[int]) -> dict[int, dict[int, str]]:
    """Busca en Oracle los prestadores de los préstamos de cada persona."""
    por_persona = defaultdict(dict)
    for tanda in batched(sorted(ids), 900):
        parametros = {f"p{i}": valor for i, valor in enumerate(tanda)}
        binds = ", ".join(f":{nombre}" for nombre in parametros)
        _, filas = oracle_client.ejecutar_consulta(f"""
            SELECT DISTINCT p.idpersona, p.idprestador, TRIM(pr.descripcion)
            FROM prestaprod.prestamo p
            JOIN prestaprod.prestador pr ON pr.idprestador = p.idprestador
            WHERE p.idpersona IN ({binds})
        """, parametros, timeout_ms=8000)
        for persona, prestador, nombre in filas:
            por_persona[persona][prestador] = nombre or f"Prestador #{prestador}"
    return dict(por_persona)


def prestadores_por_lista() -> dict[Lista, PrestadoresLista]:
    """Identifica los prestadores por las cuotas o, si CoopYa no las guardó, por las personas."""
    with cursor_coopya() as cursor:
        cursor.execute("""
            SELECT DISTINCT d.Banco, d.NroArchivo, m.IdPrestamo, d.IdPersona
            FROM dbo.CuentaCorrienteDesglose d
            JOIN mig.Cuota m ON m.IdCuota = d.IdCuota
            JOIN mig.Prestamo p ON p.IdPrestamo = m.IdPrestamo AND p.IdPersona = d.IdPersona
                                AND p.Producto = d.ProductoCuota
            JOIN dbo.vw_PersonaCuotaUnificada u ON u.Producto = d.ProductoCuota AND u.IdCuota = d.IdCuota
                 AND u.IdPersona = d.IdPersona AND TRY_CONVERT(bigint, u.IdOtorgamiento) = m.IdPrestamo
            WHERE d.NroArchivo IS NOT NULL AND d.ProductoCuota IN ('SE', 'AS')
              AND d.Banco IN ('BAPRO', 'NACION', 'ICBC', 'COMERCIO')
        """)
        vinculos = cursor.fetchall()
        sin_detalle = personas_sin_detalle(cursor)
        solo_cuota_social = listas_solo_cuota_social(cursor)

    por_prestamo = defaultdict(set)
    for ids in batched(sorted({r.IdPrestamo for r in vinculos}), 500):
        parametros = {f"p{i}": valor for i, valor in enumerate(ids)}
        binds = ", ".join(f":{nombre}" for nombre in parametros)
        _, filas = oracle_client.ejecutar_consulta(f"""
            SELECT p.idprestamo, p.idpersona, p.idprestador, TRIM(pr.descripcion)
            FROM prestaprod.prestamo p
            JOIN prestaprod.prestador pr ON pr.idprestador = p.idprestador
            WHERE p.idprestamo IN ({binds})
        """, parametros, timeout_ms=8000)
        for prestamo, persona, prestador, nombre in filas:
            por_prestamo[prestamo, persona].add((prestador, nombre or f"Prestador #{prestador}"))

    resultado = defaultdict(dict)
    for canal, numero, prestamo, persona in vinculos:
        coincidencias = por_prestamo[prestamo, persona]
        if len(coincidencias) == 1:
            prestador, nombre = next(iter(coincidencias))
            resultado[canal, numero][prestador] = nombre

    listas = {lista: PrestadoresLista("solo_cuota_social", {}) for lista in solo_cuota_social}
    por_persona = prestadores_de_personas({p for ids in sin_detalle.values() for p in ids if p is not None})
    for lista, personas in sin_detalle.items():
        if comun := prestador_comun(personas, por_persona):
            listas[lista] = PrestadoresLista("personas", comun)
    for lista, prestadores in resultado.items():
        listas[lista] = PrestadoresLista("cuotas", prestadores)
    return listas
