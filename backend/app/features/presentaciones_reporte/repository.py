"""Lectura de las auditorías de presentaciones generadas en CoopYa SQL."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import Literal

from app.integrations.coopya_db_client import coopya_db_client

Canal = Literal["BAPRO", "NACION", "ICBC", "COMERCIO"]


@dataclass(frozen=True)
class Auditoria:
    tabla: str
    importe: str
    campo_fecha_impacto: str
    tabla_detalle: str | None = None
    total: str | None = None
    generada: str = "1 = 1"

    @property
    def detalle(self):
        """Devuelve la tabla de débitos y su vínculo con la presentación."""
        if self.tabla_detalle:
            return self.tabla_detalle, "d.IdAuditoria = a.IdAuditoria"
        return self.tabla, "d.NroArchivo = a.NroArchivo"


AUDITORIAS: dict[Canal, Auditoria] = {
    "BAPRO": Auditoria(
        "PresentacionBaproAuditoria", "Importe", "FechaVencimiento",
        generada="COALESCE(a.TipoExportacion, '') NOT IN ('Externo', 'Externa')",
    ),
    "NACION": Auditoria(
        "PresentacionNacionAuditoria", "Det_Importe", "Cab_FechaTopeRendicion",
        "PresentacionNacionAuditoriaDetalle",
        "Pie_TotalDebitar",
        generada="""COALESCE(a.TipoExportacion, '') NOT IN ('Externo', 'Externa')
                    AND NOT EXISTS (
                        SELECT 1 FROM dbo.PresentacionNacionArchivos f
                        WHERE f.NroArchivo = a.NroArchivo AND f.Tipo = 'Externa'
                    )""",
    ),
    "ICBC": Auditoria(
        "PresentacionIcbcAuditoria", "Det_MontoDebito", "Cab_FechaVencimiento",
        "PresentacionIcbcAuditoriaDetalle",
        "Pie_SumatoriaMontosIndividuales",
    ),
    "COMERCIO": Auditoria("PresentacionComercioAuditoria", "Importe", "FechaVencimiento"),
}


@contextmanager
def cursor_coopya():
    """Abre la conexión configurada para CoopYa SQL."""
    with coopya_db_client._connection() as conn:
        if conn is None:
            raise RuntimeError("Conexión con CoopYa SQL deshabilitada")
        yield conn.cursor()


def entero(campo: str) -> str:
    """Convierte los campos numéricos de ancho fijo y conserva los vacíos como NULL."""
    return f"TRY_CONVERT(bigint, NULLIF(LTRIM(RTRIM({campo})), ''))"


def total_completo(campo: str) -> str:
    """Devuelve el total solo si todos los débitos del grupo tienen importe válido."""
    importe = entero(campo)
    return f"CASE WHEN COUNT_BIG({importe}) = COUNT_BIG(*) THEN SUM({importe}) END"


def cabeceras(canal: Canal, auditoria: Auditoria, por_numero: bool) -> str:
    """Normaliza una cabecera por número de archivo, también en auditorías planas."""
    fecha_archivo = f"LTRIM(RTRIM(a.{auditoria.campo_fecha_impacto}))"
    fecha_iso = fecha_archivo
    if canal == "BAPRO":
        # El archivo BAPRO guarda DDMMAAAA. Los demás canales guardan AAAAMMDD.
        fecha_iso = f"SUBSTRING({fecha_archivo}, 5, 4) + SUBSTRING({fecha_archivo}, 3, 2) + LEFT({fecha_archivo}, 2)"
    fecha = f"TRY_CONVERT(date, CASE WHEN LEN({fecha_archivo}) = 8 THEN {fecha_iso} END, 112)"
    if auditoria.tabla_detalle:
        campos = f"""
            a.Id AS IdAuditoria, a.NombreArchivo, a.FechaGeneracion, a.UsuarioId,
            {fecha} AS FechaImpacto, CAST(NULL AS date) AS FechaImpactoHasta,
            a.TipoExportacion, a.TipoImporte,
            {entero('a.Pie_CantidadRegistros')} AS Registros,
            {entero(f'a.{auditoria.total}')} AS ImporteCentavos
        """
        agrupar = ""
    else:
        campos = f"""
            MIN(a.Id) AS IdAuditoria, MAX(a.NombreArchivo) AS NombreArchivo,
            MAX(a.FechaGeneracion) AS FechaGeneracion, MAX(a.UsuarioId) AS UsuarioId,
            MIN({fecha}) AS FechaImpacto, NULLIF(MAX({fecha}), MIN({fecha})) AS FechaImpactoHasta,
            MAX(a.TipoExportacion) AS TipoExportacion, MAX(a.TipoImporte) AS TipoImporte,
            COUNT_BIG(*) AS Registros, {total_completo(f'a.{auditoria.importe}')} AS ImporteCentavos
        """
        agrupar = "GROUP BY a.NroArchivo"
    numero = "AND a.NroArchivo = ?" if por_numero else ""
    return f"""
        SELECT '{canal}' AS Canal, a.NroArchivo, {campos}
        FROM dbo.{auditoria.tabla} a
        WHERE {auditoria.generada} {numero}
        {agrupar}
    """


def listar_presentaciones(
    canal: Canal | None,
    nro_archivo: int | None,
    archivo: str | None,
    desde: date | None,
    hasta: date | None,
    tipo_organismo_id: int | None,
    offset: int,
    limite: int,
) -> tuple[list[dict], bool]:
    """Filtra cabeceras completas y devuelve una página en orden de generación."""
    canales = [canal] if canal else list(AUDITORIAS)
    bloques = []
    parametros = []
    for codigo in canales:
        auditoria = AUDITORIAS[codigo]
        sql = cabeceras(codigo, auditoria, nro_archivo is not None)
        if nro_archivo is not None:
            parametros.append(nro_archivo)
        if tipo_organismo_id is not None:
            tabla, enlace = auditoria.detalle
            sql = f"""
                SELECT a.* FROM ({sql}) a
                WHERE EXISTS (
                    SELECT 1 FROM dbo.{tabla} d
                    JOIN dbo.Personas p ON p.Id = d.IdPersona
                    WHERE {enlace} AND p.Tipo = ?
                )
            """
            parametros.append(tipo_organismo_id)
        bloques.append(sql)

    condiciones = []
    if archivo and archivo.strip():
        condiciones.append("CHARINDEX(?, a.NombreArchivo) > 0")
        parametros.append(archivo.strip())
    if desde:
        condiciones.append("a.FechaGeneracion >= CONVERT(datetime2, ?, 23)")
        parametros.append(desde.isoformat())
    if hasta:
        condiciones.append("CONVERT(date, a.FechaGeneracion) <= CONVERT(date, ?, 23)")
        parametros.append(hasta.isoformat())
    where = "WHERE " + " AND ".join(condiciones) if condiciones else ""
    origen = " UNION ALL ".join(bloques)
    parametros.extend((offset, limite + 1))
    with cursor_coopya() as cursor:
        cursor.execute(f"""
            SELECT a.Canal AS canal, a.NroArchivo AS nro_archivo, a.NombreArchivo AS nombre_archivo,
                   a.FechaGeneracion AS fecha_generacion, a.FechaImpacto AS fecha_impacto,
                   a.FechaImpactoHasta AS fecha_impacto_hasta, a.TipoExportacion AS tipo_exportacion,
                   a.TipoImporte AS tipo_importe, a.Registros AS registros,
                   a.ImporteCentavos AS importe_centavos
            FROM ({origen}) a
            {where}
            ORDER BY a.FechaGeneracion DESC, a.Canal, a.NroArchivo DESC
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """, parametros)
        columnas = [columna[0] for columna in cursor.description]
        filas = cursor.fetchall()
    return [dict(zip(columnas, fila)) for fila in filas[:limite]], len(filas) > limite


def obtener_detalle(canal: Canal, nro_archivo: int) -> dict | None:
    """Resume los débitos por tipo de organismo y por organismo del padrón."""
    auditoria = AUDITORIAS[canal]
    tabla, _ = auditoria.detalle
    cabecera = cabeceras(canal, auditoria, por_numero=True)
    with cursor_coopya() as cursor:
        cursor.execute(f"""
            SELECT a.IdAuditoria, u.Usuario
            FROM ({cabecera}) a
            LEFT JOIN dbo.Usuarios u ON u.Id = a.UsuarioId
        """, nro_archivo)
        cabecera_fila = cursor.fetchone()
        if cabecera_fila is None:
            return None

        campo_vinculo = "IdAuditoria" if auditoria.tabla_detalle else "NroArchivo"
        valor_vinculo = cabecera_fila[0] if auditoria.tabla_detalle else nro_archivo
        cursor.execute(f"""
            SELECT GROUPING(p.Organismo) AS es_tipo,
                   CASE WHEN GROUPING(p.Organismo) = 1 THEN p.Tipo ELSE p.Organismo END AS id,
                   CASE WHEN GROUPING(p.Organismo) = 1 THEN t.Nombre ELSE o.Nombre END AS nombre,
                   COUNT_BIG(*) AS registros, COUNT_BIG(DISTINCT p.Id) AS personas,
                   {total_completo(f'd.{auditoria.importe}')} AS importe_centavos
            FROM dbo.{tabla} d
            LEFT JOIN dbo.Personas p ON p.Id = d.IdPersona
            LEFT JOIN dbo.TipoOrganismos t ON t.Id = p.Tipo
            LEFT JOIN dbo.Organismos o ON o.Id = p.Organismo
            WHERE d.{campo_vinculo} = ?
            GROUP BY GROUPING SETS ((p.Tipo, t.Nombre), (p.Organismo, o.Nombre))
            ORDER BY es_tipo DESC, registros DESC, nombre, id
        """, valor_vinculo)
        columnas = [columna[0] for columna in cursor.description]
        tipos, organismos = [], []
        for fila in cursor.fetchall():
            grupo = dict(zip(columnas, fila))
            codigo = grupo.pop("id")
            if grupo.pop("es_tipo"):
                tipos.append({"tipo_id": codigo, **grupo})
            else:
                organismos.append({"organismo_id": codigo, **grupo})

    return {
        "operador": cabecera_fila[1],
        "personas": sum(tipo["personas"] for tipo in tipos),
        "tipos_organismo": tipos,
        "organismos": organismos,
    }
