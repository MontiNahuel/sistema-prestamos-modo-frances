"""Auditoría de solo lectura. Ejecutar desde backend con python -m scripts.auditar_cobrados_oracle."""

from argparse import ArgumentParser
from datetime import date, datetime, time
from pathlib import Path
import subprocess

from app.integrations.oracle_client import oracle_client


OBJETOS = """
    SELECT object_type, object_name
    FROM all_objects
    WHERE owner = 'PRESTAPROD'
      AND object_type IN ('TABLE', 'VIEW', 'MATERIALIZED VIEW', 'SYNONYM')
    ORDER BY object_type, object_name
"""

COLUMNAS = """
    SELECT owner, table_name, column_name, data_type
    FROM all_tab_columns
    WHERE table_name LIKE 'SC!_FE!_%' ESCAPE '!'
       OR table_name LIKE '%FACTUR%'
       OR column_name IN ('COMPROBANTE_AFIP', 'IDTIPORIGEN', 'CAE')
       OR (owner = 'PRESTAPROD' AND (
        table_name = 'MV_PRESTAMOS_MORA_COMPLETA'
        OR table_name IN ('COBRO', 'COBRODETALLE', 'PRESTAMOCUENTACORRIENTE',
                          'COBROBNA', 'COBROBNADETALLE', 'COBROMP', 'COBROMPDETALLE')
        OR column_name IN ('IDCOBROBNAREG', 'IDCOBROMPREG', 'IDCOBROBNA', 'IDCOBROMP',
                           'IDPRESENTACIONMENSUALENV', 'IDCOBROREG')
    ))
    ORDER BY owner, table_name, column_id
"""

SINONIMOS = """
    SELECT owner, synonym_name, table_owner, table_name, db_link
    FROM all_synonyms
    WHERE synonym_name LIKE 'SC!_FE!_%' ESCAPE '!'
       OR table_name LIKE 'SC!_FE!_%' ESCAPE '!'
       OR synonym_name LIKE '%FACTUR%' OR table_name LIKE '%FACTUR%'
    ORDER BY owner, synonym_name
"""

CLAVES = """
    SELECT fk.table_name, origen.column_name, pk.owner, pk.table_name, destino.column_name
    FROM all_constraints fk
    JOIN all_constraints pk ON pk.owner = fk.r_owner AND pk.constraint_name = fk.r_constraint_name
    JOIN all_cons_columns origen ON origen.owner = fk.owner AND origen.constraint_name = fk.constraint_name
    JOIN all_cons_columns destino ON destino.owner = pk.owner AND destino.constraint_name = pk.constraint_name
                                  AND destino.position = origen.position
    WHERE fk.constraint_type = 'R'
      AND (fk.owner = 'PRESTAPROD' OR pk.owner = 'PRESTAPROD')
      AND (fk.table_name LIKE 'SC!_FE!_%' ESCAPE '!' OR pk.table_name LIKE 'SC!_FE!_%' ESCAPE '!'
           OR fk.table_name IN ('COBROBNADETALLE', 'COBROMPDETALLE', 'COBRODETALLE', 'PRESTAMOCUENTACORRIENTE')
           OR pk.table_name IN ('COBROBNADETALLE', 'COBROMPDETALLE', 'COBRODETALLE', 'PRESTAMOCUENTACORRIENTE'))
    ORDER BY fk.table_name, fk.constraint_name, origen.position
"""

DEPENDENCIAS = """
    SELECT referenced_name, owner, name, type
    FROM all_dependencies
    WHERE referenced_owner = 'PRESTAPROD'
      AND (referenced_name LIKE 'SC!_FE!_%' ESCAPE '!'
           OR referenced_name IN ('MV_PRESTAMOS_MORA_COMPLETA', 'COBROBNADETALLE',
                                  'COBROMPDETALLE', 'COBRODETALLE', 'PRESTAMOCUENTACORRIENTE'))
    ORDER BY referenced_name, owner, name
"""

DEFINICION_MV = """
    SELECT mview_name, query
    FROM all_mviews
    WHERE owner = 'PRESTAPROD' AND mview_name = 'MV_PRESTAMOS_MORA_COMPLETA'
"""


RUTA_SQL = Path(__file__).resolve().parents[1] / 'app/features/revisar_cobrados/consulta.sql'


def _consulta_detalle(sql: str) -> tuple[str, str]:
    ctes, select = sql.rsplit('\nSELECT r.fuente_cobro', 1)
    detalle = 'SELECT r.fuente_cobro' + select.rsplit('\nORDER BY ', 1)[0]
    return ctes, detalle


def sql_cobertura() -> str:
    """Reutiliza los cruces del reporte y cuenta filas sin imprimir datos de clientes."""
    ctes, detalle = _consulta_detalle(RUTA_SQL.read_text(encoding='utf-8'))
    return f"""
        {ctes}, detalle AS ({detalle})
        SELECT fuente_cobro, banco, estado_facturacion, COUNT(*) AS registros,
               COUNT(CASE WHEN estado_lote = 2 THEN 1 END) AS registros_de_lote_procesado,
               COUNT(CASE WHEN estado_lote = 2 AND fecha_recepcion IS NULL THEN 1 END) AS procesados_sin_fecha_recepcion,
               COUNT(CASE WHEN estado_lote = 2 AND id_movimiento IS NULL THEN 1 END) AS procesados_sin_asiento,
               COUNT(id_movimiento) AS con_asiento,
               COUNT(fecha_movimiento) AS con_fecha_movimiento,
               COUNT(importe_aplicado) AS con_monto_aplicado,
               COUNT(cuota_social_verificada) AS con_cuota_social_verificada
        FROM detalle
        GROUP BY fuente_cobro, banco, estado_facturacion
        ORDER BY fuente_cobro, banco, estado_facturacion
    """


def sql_comparativa(sql: str) -> str:
    """Cuenta coincidencias para una versión de la consulta."""
    ctes, detalle = _consulta_detalle(sql)
    return f"""
        {ctes}, detalle AS ({detalle})
        SELECT CASE WHEN GROUPING(banco) = 1 THEN 'TOTAL' ELSE banco END AS banco,
               COUNT(*) AS registros,
               COUNT(id_movimiento) AS asientos,
               COUNT(CASE WHEN comprobante_afip <> 'no encontrado' THEN 1 END) AS vinculados,
               NVL(ROUND(SUM(CASE WHEN comprobante_afip <> 'no encontrado' THEN importe_cobrado ELSE 0 END), 2), 0)
                   AS cobrado_con_vinculo
        FROM detalle
        GROUP BY ROLLUP(banco)
        ORDER BY GROUPING(banco) DESC, banco
    """


def comparar(revision_antes: str, parametros: dict) -> None:
    """Ejecuta el SQL anterior y el actual sobre el mismo snapshot de Oracle."""
    anterior = subprocess.check_output(
        ['git', 'show', f'{revision_antes}:backend/app/features/revisar_cobrados/consulta.sql'],
        cwd=RUTA_SQL.parent, encoding='utf-8',
    )
    actual = RUTA_SQL.read_text(encoding='utf-8')
    with oracle_client.cursor_consulta('SET TRANSACTION READ ONLY', timeout_ms=180_000) as cursor:
        resultados = []
        for sql in (anterior, actual):
            cursor.execute(sql_comparativa(sql), parametros)
            resultados.append({fila[0]: tuple(fila[1:]) for fila in cursor})
    antes, ahora = resultados
    print('Banco\tRegistros antes\tRegistros ahora\tAsientos antes\tAsientos ahora\t'
          'Vinculados antes\tVinculados ahora\tDiferencia de vínculos\t'
          'Cobrado con vínculo antes\tCobrado con vínculo ahora\tDiferencia de importe')
    for banco in sorted(antes.keys() | ahora.keys(), key=lambda banco: (banco != 'TOTAL', banco)):
        registros_antes, asientos_antes, vinculados_antes, cobrado_antes = antes.get(banco, (0, 0, 0, 0))
        registros_ahora, asientos_ahora, vinculados_ahora, cobrado_ahora = ahora.get(banco, (0, 0, 0, 0))
        print(banco, registros_antes, registros_ahora, asientos_antes, asientos_ahora,
              vinculados_antes, vinculados_ahora, vinculados_ahora - vinculados_antes, cobrado_antes,
              cobrado_ahora, round(cobrado_ahora - cobrado_antes, 2), sep='\t')


def mostrar(titulo: str, sql: str, parametros: dict | None = None) -> None:
    columnas, filas = oracle_client.ejecutar_consulta(sql, parametros, timeout_ms=180_000)
    print(f'\n{titulo}')
    print('\t'.join(columnas))
    for fila in filas:
        print('\t'.join('' if valor is None else str(valor) for valor in fila))


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--desde', type=date.fromisoformat)
    parser.add_argument('--hasta', type=date.fromisoformat)
    parser.add_argument('--banco-id', type=int)
    parser.add_argument('--prestador-id', type=int)
    parser.add_argument('--comparar', action='store_true', help='Compara el cruce original con el actual por banco y total.')
    parser.add_argument('--revision-antes', default='4e405a7', help='Revisión de Git para el SQL anterior.')
    args = parser.parse_args()
    if bool(args.desde) != bool(args.hasta) or (args.desde and args.desde > args.hasta):
        parser.error('Indicá un rango válido con --desde y --hasta en formato AAAA-MM-DD.')

    if args.comparar and not args.desde:
        parser.error('--comparar requiere --desde y --hasta.')
    if not args.comparar:
        mostrar('Objetos visibles en PRESTAPROD', OBJETOS)
        mostrar('Columnas de la MV y tablas relacionadas', COLUMNAS)
        mostrar('Sinónimos y enlaces visibles de facturación', SINONIMOS)
        mostrar('Definición de la vista materializada', DEFINICION_MV)
        mostrar('Claves foráneas declaradas', CLAVES)
        mostrar('Objetos dependientes', DEPENDENCIAS)
    if args.desde and args.hasta:
        parametros = {
            'fecha_desde': datetime.combine(args.desde, time.min),
            'fecha_hasta': datetime.combine(args.hasta, time.min),
            'banco_id': args.banco_id,
            'prestador_id': args.prestador_id,
            'periodo_haber': None,
            'tipo_prestamo': None,
            'lista': None,
        }
        if args.comparar:
            comparar(args.revision_antes, parametros)
        else:
            mostrar('Cobertura del cruce por banco y estado de facturación', sql_cobertura(), parametros)


if __name__ == '__main__':
    main()
