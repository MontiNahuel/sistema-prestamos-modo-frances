"""Resultados bancarios para la exclusión opcional de la proyección de cuota social."""

from collections import defaultdict
from datetime import date
import re
from typing import NamedTuple
from unicodedata import normalize

from app.integrations.coopya_db_client import coopya_db_client
from app.integrations.oracle_client import oracle_client


SQL_MV = '''
    WITH ultimas AS (
        SELECT v.idpersona, v.documento_nro, v.documento_tipo, v.fechageneracion,
               v.estado_presentacion, v.motivo_mora,
               DENSE_RANK() OVER (PARTITION BY v.idpersona ORDER BY v.fechageneracion DESC) AS orden
        FROM prestaprod.mv_prestamos_mora_completa v
        WHERE v.fechageneracion = v.ultima_vez_presentado AND v.idpersona IS NOT NULL
          AND (TRIM(v.motivo_mora) IS NOT NULL
               OR UPPER(TRIM(v.estado_presentacion)) NOT IN ('PENDIENTE', 'NO PRESENTADO'))
    )
    SELECT DISTINCT idpersona, documento_nro, documento_tipo, fechageneracion, estado_presentacion, motivo_mora
    FROM ultimas
    WHERE orden = 1
'''

SQL_RESPUESTAS_COOPYA = '''
    WITH respondidas AS (
        SELECT v.IdPersona, v.Clase, v.ResultadoCrudo, v.EstadoMov,
               CASE WHEN ab.FechaRespuesta IS NOT NULL THEN ab.CodigoRespuesta
                    WHEN dn.FechaRespuesta IS NOT NULL THEN CONVERT(varchar(60), dn.Det_Estado)
                    WHEN ac.FechaRespuesta IS NOT NULL THEN ac.CodigoRespuesta END AS Codigo,
               COALESCE(cb.Descripcion, cn.Descripcion,
                        CASE WHEN dn.FechaRespuesta IS NOT NULL THEN dn.Det_DescripcionRechazo END,
                        CASE WHEN ac.FechaRespuesta IS NOT NULL THEN ac.DescRechazo END) AS Motivo,
               COALESCE(original.FechaEnvio, o.FechaInsert, d.FechaGeneracion, v.FechaImpacto) AS FechaEnvio,
               COALESCE(v.IdMovimientoOrigen, v.IdMovimiento) AS Intento,
               v.IdMovimiento, v.IdDesglose
        FROM dbo.vw_CuotaImputacionParte v
        JOIN dbo.CuentaCorrienteDesglose d ON d.Id=v.IdDesglose AND d.IdPersona=v.IdPersona
        JOIN dbo.PersonasRepositorio m ON m.Id=v.IdMovimiento AND m.IdPersona=v.IdPersona
        LEFT JOIN dbo.PersonasRepositorio o ON v.Clase='REVERSION' AND o.Id=v.IdMovimientoOrigen AND o.IdPersona=v.IdPersona
        LEFT JOIN dbo.PresentacionBaproAuditoria ab ON m.Banco='BAPRO' AND ab.Id=m.PresentacionId_Det
        LEFT JOIN dbo.PresentacionNacionAuditoriaDetalle dn ON m.Banco='NACION' AND dn.Id=m.PresentacionId_Det
        LEFT JOIN dbo.PresentacionComercioAuditoria ac ON m.Banco='COMERCIO' AND ac.Id=m.PresentacionId_Det
        OUTER APPLY (
            SELECT TOP 1 g.FechaGeneracion AS FechaEnvio
            FROM dbo.CuentaCorrienteDesglose g
            WHERE g.IdMovimiento=o.Id AND g.IdPersona=v.IdPersona AND g.FechaGeneracion IS NOT NULL
            ORDER BY CASE WHEN g.ProductoCuota='CS' AND g.IdCuota=v.IdCuota THEN 0 ELSE 1 END,
                     g.FechaGeneracion DESC, g.Id DESC
        ) original
        OUTER APPLY (
            SELECT TOP 1 k.Descripcion FROM dbo.CodigueraErrorBapro k
            WHERE ab.FechaRespuesta IS NOT NULL AND k.Activo=1
              AND k.Codigo=RIGHT('000'+LTRIM(RTRIM(ab.CodigoRespuesta)),3)
            ORDER BY k.Id
        ) cb
        OUTER APPLY (
            SELECT TOP 1 k.Descripcion FROM dbo.CodigueraErrorBna k
            WHERE dn.FechaRespuesta IS NOT NULL AND k.Activo=1
              AND k.Estado=RIGHT('0'+LTRIM(RTRIM(CONVERT(varchar(60), dn.Det_Estado))),2)
              AND (NULLIF(LTRIM(RTRIM(k.MotivoTexto)), '') IS NULL
                   OR CHARINDEX(LTRIM(RTRIM(k.MotivoTexto)), dn.Det_DescripcionRechazo)>0)
            ORDER BY CASE WHEN NULLIF(LTRIM(RTRIM(k.MotivoTexto)), '') IS NULL THEN 1 ELSE 0 END, k.Id
        ) cn
        WHERE v.Producto='CS' AND v.Clase IN ('BANCO','REVERSION')
          AND (v.Clase='BANCO' OR COALESCE(original.FechaEnvio, o.FechaInsert) IS NOT NULL)
          AND (v.Clase='REVERSION' OR v.EstadoMov <> 'PENDIENTE'
               OR (ab.FechaRespuesta IS NOT NULL AND NULLIF(LTRIM(RTRIM(ab.CodigoRespuesta)), '') IS NOT NULL)
               OR (dn.FechaRespuesta IS NOT NULL AND NULLIF(LTRIM(RTRIM(dn.Det_Estado)), '') IS NOT NULL)
               OR (ac.FechaRespuesta IS NOT NULL AND NULLIF(LTRIM(RTRIM(ac.CodigoRespuesta)), '') IS NOT NULL))
    ), ultimas AS (
        SELECT *, ROW_NUMBER() OVER (
            PARTITION BY IdPersona ORDER BY FechaEnvio DESC, Intento DESC, IdMovimiento DESC, IdDesglose DESC
        ) AS orden
        FROM respondidas WHERE FechaEnvio IS NOT NULL
    )
    SELECT IdPersona, CONVERT(char(10), FechaEnvio, 23), Clase, ResultadoCrudo, EstadoMov, Codigo, Motivo
    FROM ultimas WHERE orden=1
'''

class MotivoRespuesta(NamedTuple):
    nombre: str
    patron: str
    codigos: tuple[str, ...] = ()
    excluir_por_defecto: bool = True


MOTIVOS_RESPUESTA = {
    'reversion': MotivoRespuesta('Reversión', r'^(?!.*RECHAZ).*REVERS', ('R29',)),
    'cuenta_cerrada': MotivoRespuesta('Cuenta cerrada o suspendida', r'\b(?:CUENTA|CTA\.?)\s*(?:CERRAD|SUSPEND)', ('R02',)),
    'cuenta_bloqueada': MotivoRespuesta('Cuenta bloqueada', r'\b(?:CUENTA|CTA\.?)\s*BLOQUE'),
    'cuenta_inactiva': MotivoRespuesta('Cuenta inactiva', r'\b(?:CUENTA|CTA\.?)\s*INACTIV'),
    'cuenta_invalida': MotivoRespuesta('Cuenta inexistente, inválida o no habilitada',
                                     r'\b(?:CUENTA|CTA\.?)\s*(?:INEXIST|INEX\.|INVALID|NO HABILIT)', ('R03', 'R04')),
    'cliente_baja': MotivoRespuesta('Cliente dado de baja', r'\bCLIENTE DADO DE BAJA\b'),
    'baja_servicio': MotivoRespuesta('Baja de servicio', r'\bBAJA DE SERVICIO\b', ('R15',)),
    'cliente_no_adherido': MotivoRespuesta('Cliente no adherido', r'\bCLIENTE NO ADHERIDO\b', ('R34',)),
    'orden_no_pagar': MotivoRespuesta('Orden de no pagar', r'\bORDEN DE NO PAGAR\b', ('R08',)),
    'stop_debito': MotivoRespuesta('Stop débito', r'\bSTOP DEBITO\b'),
    'falta_fondos': MotivoRespuesta('Falta de fondos o monto superior al disponible',
                                    r'\b(?:FALTA DE FONDOS|FONDOS INSUFICIENTES|MONTO SUP\.?\s*(?:ERIOR\s*)?AL DISPONIBLE)\b',
                                    ('R10',), excluir_por_defecto=False),
}
MOTIVOS_PREDETERMINADOS = frozenset(codigo for codigo, motivo in MOTIVOS_RESPUESTA.items() if motivo.excluir_por_defecto)


def _normalizar(valor) -> str:
    return ' '.join(normalize('NFKD', str(valor or '')).encode('ascii', 'ignore').decode().upper().split())


def _descarta(motivos_exclusion: set[str] | frozenset[str], *valores) -> bool:
    textos = [_normalizar(valor) for valor in valores if valor]
    for codigo in motivos_exclusion:
        motivo = MOTIVOS_RESPUESTA[codigo]
        if any(texto in motivo.codigos or re.search(motivo.patron, texto) for texto in textos):
            return True
    return False


def _dni(valor) -> str:
    return re.sub(r'[ .-]', '', str(valor or '')).lstrip('0')


def _cruzar_respuestas(personas, oracle, coopya, motivos_exclusion: set[str]) -> dict[int, list[date | None]]:
    """Devuelve las altas de personas activas descartadas, agrupadas por tipo."""
    legado = {}
    for persona_id, documento, tipo_doc, envio, estado, motivo in oracle:
        persona = personas.get(persona_id)
        if not persona or persona[1] != 1 or _normalizar(tipo_doc).replace('.', '') != 'DNI':
            continue
        dni = _dni(persona[2])
        if not dni.isdigit() or dni != _dni(documento):
            continue
        bloquea = _descarta(motivos_exclusion, estado, motivo)
        anterior = legado.get(persona_id)
        if not anterior or envio.date() > anterior[0]:
            legado[persona_id] = (envio.date(), bloquea)
        elif envio.date() == anterior[0]:
            # Conserva a quien tiene otro resultado definitivo no bloqueante en el mismo día de Oracle.
            legado[persona_id] = (anterior[0], anterior[1] and bloquea)

    for persona_id, envio, clase, resultado, estado, codigo, motivo in coopya:
        if persona_id not in personas:
            continue
        fecha_envio = date.fromisoformat(envio)
        anterior = legado.get(persona_id)
        if anterior is None or fecha_envio >= anterior[0]:
            bloquea = ('reversion' in motivos_exclusion if clase == 'REVERSION'
                       else estado != 'COBRADO' and _descarta(motivos_exclusion, resultado, codigo, motivo))
            legado[persona_id] = (fecha_envio, bloquea)

    descartados = defaultdict(list)
    for persona_id, (_, bloquea) in legado.items():
        if bloquea:
            tipo, _, _, alta = personas[persona_id]
            descartados[tipo].append(date.fromisoformat(alta) if alta else None)
    return dict(descartados)


def padron_con_respuestas(tipos: set[int], motivos_exclusion: set[str]) -> dict[int, list[tuple[date | None, int, int, int]]]:
    """Lee un padrón y separa por tipo y alta a activos, no activos y descartados bancarios."""
    marcas = ','.join('?' for _ in tipos)
    with coopya_db_client._connection() as conn:
        if conn is None:
            raise RuntimeError('Conexión a CoopYa deshabilitada')
        cursor = conn.cursor()
        cursor.execute(f'''
            SELECT p.Id,p.Tipo,p.TipoDoc,p.NumeroDoc,CONVERT(char(10),p.FechaAlta,23),p.Estado
            FROM dbo.Personas p
            JOIN dbo.TipoPlanesCs cs ON cs.Id=p.PlanId_CuotaSocial AND cs.Activo=1
            WHERE p.Tipo IN ({marcas})
        ''', tuple(sorted(tipos)))
        conteos = defaultdict(lambda: [0, 0, 0])
        personas = {}
        for id_persona, tipo, tipo_doc, doc, alta, estado in cursor:
            fecha_alta = date.fromisoformat(alta) if alta else None
            conteos[tipo, fecha_alta][0 if estado == 1 else 1] += 1
            if estado == 1:
                personas[id_persona] = (tipo, tipo_doc, doc, alta)
        cursor.execute(SQL_RESPUESTAS_COOPYA)
        coopya = cursor.fetchall()
    _, oracle = oracle_client.ejecutar_consulta(SQL_MV, timeout_ms=75_000)
    for tipo, fechas in _cruzar_respuestas(personas, oracle, coopya, motivos_exclusion).items():
        for fecha in fechas:
            conteos[tipo, fecha][0] -= 1
            conteos[tipo, fecha][2] += 1
    padron = defaultdict(list)
    for (tipo, fecha), (activos, inactivos, descartados) in conteos.items():
        padron[tipo].append((fecha, activos, inactivos, descartados))
    return dict(padron)
