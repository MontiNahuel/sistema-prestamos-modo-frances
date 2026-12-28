"""Presentaciones ICBC, personas y cuotas en CoopYa SQL."""

from collections import defaultdict
from dataclasses import dataclass, field
import json

from app.features.imputaciones.icbc import Registro
from app.features.presentaciones_reporte.repository import cursor_coopya
from app.integrations.coopya_db_client import coopya_db_client


@dataclass(frozen=True)
class Enviado:
    referencia: str
    id_persona: int
    cbu: str
    importe_centavos: int | None
    movimientos: int


@dataclass
class ListaEnviada:
    cantidad_pie: int | None
    tiene_respuesta: bool
    vencimiento: str = ""
    registros: list[Enviado] = field(default_factory=list)


@dataclass(frozen=True)
class Carga:
    respuestas: int
    imputados: int


def _entero(valor) -> int | None:
    texto = str(valor or "").strip()
    return int(texto) if texto.isascii() and texto.isdigit() else None


def obtener_enviadas(numeros: list[int]) -> dict[int, ListaEnviada]:
    """Devuelve lo que CoopYa tiene como enviado para cada número de lista.

    Usa la última cabecera de cada lista, igual que InsertarPresentacionIcbcRespuesta.
    """
    enviadas: dict[int, ListaEnviada] = {}
    with cursor_coopya() as cursor:
        for i in range(0, len(numeros), 1000):
            grupo = numeros[i:i + 1000]
            marcas = ",".join("?" * len(grupo))
            cabeceras = f"""
                SELECT ReferenciaDeb, MAX(Id) AS Id
                FROM dbo.PresentacionIcbcAuditoria
                WHERE ReferenciaDeb IN ({marcas})
                GROUP BY ReferenciaDeb
            """
            cursor.execute(f"""
                SELECT u.ReferenciaDeb, a.Pie_CantidadRegistros,
                       CASE WHEN EXISTS (SELECT 1 FROM dbo.PresentacionIcbcRespuesta r
                                         WHERE r.ReferenciaDeb = u.ReferenciaDeb)
                              OR EXISTS (SELECT 1 FROM dbo.PresentacionIcbcArchivos f
                                         WHERE f.ReferenciaDeb = u.ReferenciaDeb AND f.Tipo = 'RESPUESTA')
                            THEN 1 ELSE 0 END,
                       LTRIM(RTRIM(a.Cab_FechaVencimiento))
                FROM ({cabeceras}) u
                JOIN dbo.PresentacionIcbcAuditoria a ON a.Id = u.Id
            """, grupo)
            for lista, pie, respuesta, vencimiento in cursor.fetchall():
                enviadas[lista] = ListaEnviada(_entero(pie), bool(respuesta), vencimiento or "")

            cursor.execute(f"""
                SELECT u.ReferenciaDeb, d.Det_ReferenciaDebito, d.IdPersona,
                       d.Det_Bloque1CBU, d.Det_Bloque2CBU, d.Det_MontoDebito, COUNT(pr.Id)
                FROM ({cabeceras}) u
                JOIN dbo.PresentacionIcbcAuditoriaDetalle d ON d.IdAuditoria = u.Id
                LEFT JOIN dbo.PersonasRepositorio pr ON pr.PresentacionId_Det = d.Id AND pr.Banco = 'ICBC'
                GROUP BY u.ReferenciaDeb, d.Id, d.Det_ReferenciaDebito, d.IdPersona,
                         d.Det_Bloque1CBU, d.Det_Bloque2CBU, d.Det_MontoDebito
                ORDER BY d.Id
            """, grupo)
            for lista, referencia, persona, bloque1, bloque2, monto, movimientos in cursor.fetchall():
                enviadas[lista].registros.append(Enviado(
                    referencia=(referencia or "").strip(), id_persona=persona,
                    cbu=(bloque1 or "").strip() + (bloque2 or "").strip(),
                    importe_centavos=_entero(monto), movimientos=movimientos,
                ))
    return enviadas


def obtener_carga(numero: int) -> Carga:
    """Cuenta lo que quedó cargado e imputado de una lista después de enviarla."""
    with cursor_coopya() as cursor:
        cursor.execute("""
            SELECT COUNT(*), COUNT(i.Imputado)
            FROM dbo.PresentacionIcbcRespuesta r
            OUTER APPLY (
                SELECT TOP 1 1 AS Imputado
                FROM dbo.PersonasRepositorio pr
                WHERE pr.IdPersona = r.IdPersona AND pr.RespuestaId = r.Id
                  AND pr.Banco = 'ICBC' AND pr.Resultado = r.Resultado
            ) i
            WHERE r.ReferenciaDeb = ?
        """, (numero,))
        respuestas, imputados = cursor.fetchone()
    return Carga(respuestas, imputados)


@dataclass(frozen=True)
class Cuota:
    id: int
    id_persona: int
    haber: str  # AAAA-MM
    importe_centavos: int
    estado: str


def _en_grupos(sql: str, valores: list) -> list:
    """Ejecuta una consulta con IN sin superar el máximo de parámetros."""
    filas = []
    if valores:
        with cursor_coopya() as cursor:
            for i in range(0, len(valores), 1000):
                grupo = valores[i:i + 1000]
                cursor.execute(sql.format(",".join("?" * len(grupo))), grupo)
                filas.extend(cursor.fetchall())
    return filas


def listas_por_vencimiento(vencimientos: list[str]) -> list[int]:
    """Números de las presentaciones ICBC que vencen en esas fechas (AAAAMMDD)."""
    return [f[0] for f in _en_grupos("""
        SELECT DISTINCT ReferenciaDeb FROM dbo.PresentacionIcbcAuditoria
        WHERE ReferenciaDeb IS NOT NULL AND Cab_FechaVencimiento IN ({})""", vencimientos)]


def personas_por_cbu(cbus: list[str]) -> dict[str, set[int]]:
    """Busca a quién pertenece cada CBU en los medios de pago de CoopYa."""
    personas: dict[str, set[int]] = defaultdict(set)
    for valor, persona in _en_grupos(
            "SELECT Valor, IdPersona FROM dbo.MediosDePago WHERE Tipo = 2 AND Valor IN ({})", cbus):
        personas[valor.strip()].add(persona)
    return personas


def personas_por_documento(documentos: list[str]) -> dict[str, set[int]]:
    """Busca personas de CoopYa por número de documento."""
    personas: dict[str, set[int]] = defaultdict(set)
    for documento, persona in _en_grupos(
            "SELECT NumeroDoc, Id FROM dbo.Personas WHERE NumeroDoc IN ({})", documentos):
        personas[str(documento).strip().lstrip("0")].add(persona)
    return personas


def nombres(personas: list[int]) -> dict[int, tuple[str, str]]:
    """Devuelve documento y nombre para que se pueda reconocer a cada persona."""
    return {f[0]: (str(f[1] or "").strip(), f"{(f[2] or '').strip()}, {(f[3] or '').strip()}".strip(", "))
            for f in _en_grupos("SELECT Id, NumeroDoc, Apellido, Nombre FROM dbo.Personas WHERE Id IN ({})", personas)}


def cuotas_sociales(personas: list[int]) -> dict[int, list[Cuota]]:
    """Cuotas sociales que todavía se pueden cobrar, de la más nueva a la más vieja."""
    cuotas: dict[int, list[Cuota]] = defaultdict(list)
    for id_cuota, persona, haber, importe, estado in _en_grupos("""
            SELECT Id, IdPersona, CONVERT(char(7), Periodo, 120), ImporteReferencia, Estado
            FROM dbo.PersonaCuotaSocial
            WHERE FechaAnulacion IS NULL AND Estado NOT IN ('PAGADA', 'INACTIVA') AND IdPersona IN ({})
            ORDER BY IdPersona, Periodo DESC""", personas):
        cuotas[persona].append(Cuota(id_cuota, persona, haber, round((importe or 0) * 100), estado))
    return cuotas


def cuotas_de_lista(numero: int) -> dict[tuple[str, int], tuple[str, str]]:
    """Haber y estado actual de la cuota social que cobra cada renglón de una presentación."""
    with cursor_coopya() as cursor:
        cursor.execute("""
            SELECT d.Det_ReferenciaDebito, d.IdPersona, CONVERT(char(7), c.Periodo, 120), c.Estado
            FROM dbo.PresentacionIcbcAuditoriaDetalle d
            JOIN dbo.PersonasRepositorio pr ON pr.PresentacionId_Det = d.Id AND pr.Banco = 'ICBC'
            JOIN dbo.CuentaCorrienteDesglose g ON g.IdMovimiento = pr.Id AND g.Concepto = 'CUOTA_SOCIAL'
            JOIN dbo.PersonaCuotaSocial c ON c.Id = g.IdCuota
            WHERE d.IdAuditoria = (SELECT MAX(Id) FROM dbo.PresentacionIcbcAuditoria WHERE ReferenciaDeb = ?)
        """, numero)
        return {((f[0] or "").strip(), f[1]): (f[2], f[3]) for f in cursor.fetchall()}


def pendientes_por_cbu(vencimientos: list[str], cbus: set[str], cuit: str) -> dict[tuple[str, str, int], set[int]]:
    """Listas que CoopYa presentó y no tienen respuesta, por CBU, vencimiento e importe.

    Descarta las que salieron con otro CUIT: el banco las responde en otro archivo.
    """
    pendientes: dict[tuple[str, str, int], set[int]] = defaultdict(set)
    for lista, presentante, vencimiento, cbu, monto in _en_grupos("""
            SELECT a.ReferenciaDeb, LTRIM(RTRIM(a.Cab_CuitOriginante)), LTRIM(RTRIM(a.Cab_FechaVencimiento)),
                   LTRIM(RTRIM(d.Det_Bloque1CBU)) + LTRIM(RTRIM(d.Det_Bloque2CBU)), d.Det_MontoDebito
            FROM dbo.PresentacionIcbcAuditoria a
            JOIN dbo.PresentacionIcbcAuditoriaDetalle d ON d.IdAuditoria = a.Id
            JOIN dbo.PersonasRepositorio pr ON pr.PresentacionId_Det = d.Id AND pr.Banco = 'ICBC'
            WHERE pr.RespuestaId IS NULL AND a.ReferenciaDeb IS NOT NULL AND a.Cab_FechaVencimiento IN ({})""",
            vencimientos):
        importe = _entero(monto)
        if cbu in cbus and importe is not None and (presentante == cuit or not cuit):
            pendientes[cbu, vencimiento, importe].add(lista)
    return pendientes


def permisos_de(token: str) -> set[str]:
    """Permisos efectivos de la sesión, con la misma regla que aplica CoopYa."""
    with cursor_coopya() as cursor:
        cursor.execute("{CALL dbo.sp_Seguridad_ContextoPorToken (?)}", token)
        if not cursor.fetchall() or not cursor.nextset():
            return set()
        return {f[0] for f in cursor.fetchall()}


def cargar_respuesta_incompleta(token: str, lista: int, registros: list[Registro]) -> tuple[bool, str]:
    """Imputa los renglones recibidos con el procedimiento que usa CoopYa.

    El endpoint exige la lista completa; el procedimiento acepta lo recibido y no toca
    los renglones que el banco no respondió. Abre y confirma su propia transacción.
    """
    detalle = json.dumps([
        {"p": r.id_persona, "d": r.referencia, "m": f"{r.importe_centavos / 100:.2f}", "r": r.resultado}
        for r in registros
    ])
    with coopya_db_client._connection() as conexion:
        if conexion is None:
            raise RuntimeError("Conexión con CoopYa SQL deshabilitada")
        conexion.autocommit = True
        conexion.timeout = 120
        cursor = conexion.cursor()
        cursor.execute("""
            SET NOCOUNT ON;
            DECLARE @json NVARCHAR(MAX) = ?, @lista INT = ?, @cantidad INT = ?, @token NVARCHAR(36) = ?;
            DECLARE @detalles dbo.ClienteCuentaCorrienteTableType, @salida INT, @mensaje NVARCHAR(500);
            INSERT @detalles (IdPersona, Det_ReferenciaDebito, Monto, Resultado, ReferenciaDeb)
            SELECT p, d, m, r, @lista FROM OPENJSON(@json)
            WITH (p INT, d VARCHAR(15), m DECIMAL(18, 2), r VARCHAR(10));
            EXEC @salida = dbo.InsertarPresentacionIcbcRespuesta
                 @ReferenciaDeb = @lista, @CantidadEsperada = @cantidad, @Detalles = @detalles,
                 @Token = @token, @MensajeValidacion = @mensaje OUTPUT;
            SELECT Resultado = @salida, Mensaje = @mensaje;
        """, detalle, lista, len(registros), token)
        while cursor.description is None or cursor.description[0][0] != "Resultado":
            if not cursor.nextset():
                raise RuntimeError("CoopYa no devolvió el resultado de la carga")
        resultado, mensaje = cursor.fetchone()
    return resultado == 0, mensaje or ""


@dataclass(frozen=True)
class CobroRegistrado:
    id_movimiento: int
    cuotas: tuple[int, ...]


def buscar_cobro_manual(id_persona: int, marca: str) -> CobroRegistrado | None:
    """Busca en CoopYa el cobro manual que lleva la marca de nuestra operación."""
    with cursor_coopya() as cursor:
        cursor.execute("""
            SELECT m.Id, g.IdCuota FROM dbo.PersonasRepositorio m
            LEFT JOIN dbo.CuentaCorrienteDesglose g ON g.IdMovimiento = m.Id
            WHERE m.IdPersona = ? AND m.Banco = 'MANUAL' AND CHARINDEX(?, m.Motivo) > 0
              AND m.TipoMovimiento = 'PAGO_MANUAL'
        """, id_persona, marca)
        filas = cursor.fetchall()
    if not filas:
        return None
    return CobroRegistrado(filas[0][0], tuple(f[1] for f in filas if f[1] is not None))


def estado_cuota(id_cuota: int) -> str:
    """Estado actual de una cuota social en CoopYa."""
    with cursor_coopya() as cursor:
        cursor.execute("SELECT Estado FROM dbo.PersonaCuotaSocial WHERE Id = ?", id_cuota)
        fila = cursor.fetchone()
    return fila[0] if fila else ""
