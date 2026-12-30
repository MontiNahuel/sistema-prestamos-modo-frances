"""Prestadores históricos verificables de las cuotas presentadas en CoopYa."""

from collections import defaultdict
from itertools import batched

from app.features.presentaciones_reporte.repository import Canal, cursor_coopya
from app.integrations.oracle_client import oracle_client


def prestadores_por_lista() -> dict[tuple[Canal, int], dict[int, str]]:
    """Vincula las cuotas migradas con el préstamo de la misma persona en Oracle."""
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
    return dict(resultado)
