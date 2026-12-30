"""Lectura de las auditorías de presentaciones generadas en CoopYa SQL."""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
import json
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
    cuit_empresa: str | None = None  # Expresión SQL sobre la auditoría "a".
    campo_nombre_empresa: str | None = None

    @property
    def detalle(self):
        """Devuelve la tabla de débitos y su vínculo con la presentación."""
        if self.tabla_detalle:
            return self.tabla_detalle, "d.IdAuditoria = a.IdAuditoria"
        return self.tabla, "d.NroArchivo = a.NroArchivo"


# Nación no guarda el CUIT: la empresa se reconoce por la cuenta donde se acreditan los débitos.
# Titulares según PRESTAPROD.BNA_PRESENTACIONPARAMETROS. Otra cuenta queda sin identificar.
CUIT_POR_CUENTA_NACION = """
    CASE CONCAT(LTRIM(RTRIM(a.Cab_Casa)), LTRIM(RTRIM(a.Cab_Cuenta)))
        WHEN '00850005502347' THEN '30663334014' -- Claugel
    END
"""


AUDITORIAS: dict[Canal, Auditoria] = {
    "BAPRO": Auditoria(
        "PresentacionBaproAuditoria", "Importe", "FechaVencimiento",
        generada="COALESCE(a.TipoExportacion, '') NOT IN ('Externo', 'Externa')",
        cuit_empresa="a.CuitEmpresa",
        campo_nombre_empresa="NombreEmpresa",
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
        cuit_empresa=CUIT_POR_CUENTA_NACION,
    ),
    "ICBC": Auditoria(
        "PresentacionIcbcAuditoria", "Det_MontoDebito", "Cab_FechaVencimiento",
        "PresentacionIcbcAuditoriaDetalle",
        "Pie_SumatoriaMontosIndividuales",
        cuit_empresa="a.Cab_CuitOriginante",
    ),
    "COMERCIO": Auditoria("PresentacionComercioAuditoria", "Importe", "FechaVencimiento"),
}


# El CUIT de la auditoría identifica a la empresa aunque el archivo lleve otro nombre.
EMPRESA_POR_CUIT = """
    LEFT JOIN (
        SELECT LTRIM(RTRIM(e.Cuit)) AS Cuit,
               COALESCE(MAX(CASE WHEN e.Activo = 1 THEN NULLIF(LTRIM(RTRIM(e.Empresa)), '') END),
                        MAX(NULLIF(LTRIM(RTRIM(e.Empresa)), ''))) AS Nombre
        FROM dbo.Empresas e
        GROUP BY LTRIM(RTRIM(e.Cuit))
    ) empresa ON empresa.Cuit = a.EmpresaCuit
"""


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
    cuit = "CAST(NULL AS varchar(11))"
    if auditoria.cuit_empresa:
        valor = f"LTRIM(RTRIM({auditoria.cuit_empresa}))"
        cuit = f"CASE WHEN LEN({valor}) = 11 AND {valor} NOT LIKE '%[^0-9]%' THEN {valor} END"
    nombre_empresa = "CAST(NULL AS varchar(200))"
    if auditoria.campo_nombre_empresa:
        nombre_empresa = f"NULLIF(LTRIM(RTRIM(a.{auditoria.campo_nombre_empresa})), '')"
    if auditoria.tabla_detalle:
        campos = f"""
            a.Id AS IdAuditoria, a.NombreArchivo, a.FechaGeneracion, a.UsuarioId,
            {fecha} AS FechaImpacto, CAST(NULL AS date) AS FechaImpactoHasta,
            {cuit} AS EmpresaCuit, {nombre_empresa} AS EmpresaNombre,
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
            CASE WHEN MIN({cuit}) = MAX({cuit}) THEN MAX({cuit}) END AS EmpresaCuit,
            CASE WHEN MIN({cuit}) = MAX({cuit}) THEN MAX({nombre_empresa}) END AS EmpresaNombre,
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
    empresa_cuit: str | None = None,
    listas_prestador: list[tuple[Canal, int]] | None = None,
) -> tuple[list[dict], bool]:
    """Filtra cabeceras completas y devuelve una página en orden de generación."""
    if listas_prestador == []:
        return [], False
    canales = [canal] if canal else list(AUDITORIAS)
    if empresa_cuit:
        canales = [codigo for codigo in canales if AUDITORIAS[codigo].cuit_empresa]
        if not canales:
            return [], False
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
    if listas_prestador is not None:
        condiciones.append("""
            EXISTS (
                SELECT 1 FROM OPENJSON(?) WITH (canal varchar(20), numero int) listas
                WHERE listas.canal = a.Canal AND listas.numero = a.NroArchivo
            )
        """)
        parametros.append(json.dumps([
            {"canal": codigo, "numero": numero} for codigo, numero in listas_prestador
        ]))
    if empresa_cuit:
        condiciones.append("a.EmpresaCuit = ?")
        parametros.append(empresa_cuit)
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
                   a.EmpresaCuit AS empresa_cuit, COALESCE(empresa.Nombre, a.EmpresaNombre) AS empresa_nombre,
                   a.TipoImporte AS tipo_importe, a.Registros AS registros,
                   a.ImporteCentavos AS importe_centavos
            FROM ({origen}) a
            {EMPRESA_POR_CUIT}
            {where}
            ORDER BY a.FechaGeneracion DESC, a.Canal, a.NroArchivo DESC
            OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
        """, parametros)
        columnas = [columna[0] for columna in cursor.description]
        filas = cursor.fetchall()
    return [dict(zip(columnas, fila)) for fila in filas[:limite]], len(filas) > limite


def listar_empresas_presentadas() -> list[dict]:
    """Lista los CUIT registrados en las presentaciones y sus nombres de catálogo."""
    bloques = [
        cabeceras(canal, auditoria, por_numero=False)
        for canal, auditoria in AUDITORIAS.items()
        if auditoria.cuit_empresa
    ]
    origen = " UNION ALL ".join(bloques)
    with cursor_coopya() as cursor:
        cursor.execute(f"""
            WITH empresas_presentadas AS (
                SELECT EmpresaCuit, MAX(EmpresaNombre) AS EmpresaNombre
                FROM ({origen}) archivos
                WHERE EmpresaCuit IS NOT NULL
                GROUP BY EmpresaCuit
            )
            SELECT a.EmpresaCuit, COALESCE(empresa.Nombre, a.EmpresaNombre) AS Nombre
            FROM empresas_presentadas a
            {EMPRESA_POR_CUIT}
            ORDER BY Nombre, a.EmpresaCuit
        """)
        return [{"cuit": cuit, "nombre": nombre} for cuit, nombre in cursor.fetchall()]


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
