"""Conector CLI y módulo Python portable para consultar SQL Server.

Diseñado para que cualquier agente o script pueda inspeccionar y consultar
bases SQL Server (por ejemplo CoopYaBeta, CoopYaProd o LocalDB) de forma
segura, en modo solo lectura por defecto y sin depender del backend FastAPI.

Requisitos:
    pip install pyodbc
    + ODBC Driver 17/18 for SQL Server instalado en el sistema operativo.

Configuración por variables de entorno o archivo .env (busca automáticamente
./.env y ./backend/.env si no se pasa --env-file):
    SQLSERVER_SERVER   o COOPYA_DB_SERVER
    SQLSERVER_DATABASE o COOPYA_DB_NAME
    SQLSERVER_USER     o COOPYA_DB_USER
    SQLSERVER_PASSWORD o COOPYA_DB_PASSWORD
    SQLSERVER_DOMAIN   o COOPYA_DB_DOMAIN   (opcional, impersonación Windows)
    SQLSERVER_TRUSTED_CONNECTION=true       (opcional, autenticación Windows)

Ejemplos CLI:
    python scripts/sqlserver_connector.py --test
    python scripts/sqlserver_connector.py --databases
    python scripts/sqlserver_connector.py --tables --search Persona
    python scripts/sqlserver_connector.py --describe dbo.Personas
    python scripts/sqlserver_connector.py --sp dbo.MiStoredProcedure
    python scripts/sqlserver_connector.py --query "SELECT TOP 5 * FROM dbo.Personas"
    python scripts/sqlserver_connector.py --database CoopYaProd --format json --query "SELECT DB_NAME() AS db"
"""

from __future__ import annotations

import argparse
import csv
import ctypes
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
import io
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Iterator, Mapping, Optional, Sequence
import uuid

try:
    import pyodbc
except ImportError as exc:
    pyodbc = None  # type: ignore[assignment]
    _PYODBC_IMPORT_ERROR: Optional[Exception] = exc
else:
    _PYODBC_IMPORT_ERROR = None


PREFERRED_ODBC_DRIVERS: tuple[str, ...] = (
    "ODBC Driver 18 for SQL Server",
    "ODBC Driver 17 for SQL Server",
    "SQL Server Native Client 11.0",
    "SQL Native Client",
    "SQL Server",
)

_FORBIDDEN_WRITE_PATTERN = re.compile(
    r"\b("
    r"INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|"
    r"GRANT|REVOKE|DENY|BACKUP|RESTORE|SHUTDOWN|RECONFIGURE|"
    r"DBCC|WRITETEXT|UPDATETEXT|BULK|OPENROWSET|OPENDATASOURCE"
    r")\b",
    re.IGNORECASE,
)
_SELECT_INTO_PATTERN = re.compile(r"\bSELECT\b[\s\S]*?\bINTO\b", re.IGNORECASE)
_EXEC_PATTERN = re.compile(r"\bEXEC(?:UTE)?\s+([a-zA-Z0-9_.\[\]]+)", re.IGNORECASE)
_SAFE_READONLY_PROCS = frozenset({
    "sp_help",
    "sp_helptext",
    "sp_columns",
    "sp_tables",
    "sp_pkeys",
    "sp_fkeys",
    "sp_spaceused",
    "sp_who",
    "sp_who2",
})


def _strip_sql_comments_and_strings(sql: str) -> str:
    """Elimina comentarios SQL y literales de texto para validar palabras clave."""
    cleaned = re.sub(r"/\*[\s\S]*?\*/", " ", sql)
    cleaned = re.sub(r"--[^\r\n]*", " ", cleaned)
    cleaned = re.sub(r"'(?:''|[^'])*'", "''", cleaned)
    return cleaned


def assert_read_only_sql(sql: str) -> None:
    """Valida que la consulta no contenga DML/DDL ni procedimientos de escritura."""
    normalized = _strip_sql_comments_and_strings(sql).strip()
    if not normalized:
        raise ValueError("La consulta SQL está vacía.")

    match = _FORBIDDEN_WRITE_PATTERN.search(normalized)
    if match:
        raise PermissionError(
            f"Operación bloqueada en modo solo lectura: se detectó '{match.group(1).upper()}'. "
            "Use --allow-write (o allow_write=True) únicamente si desea modificar datos."
        )

    if _SELECT_INTO_PATTERN.search(normalized):
        raise PermissionError(
            "Operación bloqueada en modo solo lectura: se detectó 'SELECT ... INTO'."
        )

    for proc_match in _EXEC_PATTERN.finditer(normalized):
        proc_name = proc_match.group(1).split(".")[-1].strip("[]").lower()
        if proc_name not in _SAFE_READONLY_PROCS:
            raise PermissionError(
                f"Operación bloqueada en modo solo lectura: EXEC '{proc_match.group(1)}' "
                "no está en la lista de procedimientos de inspección permitidos."
            )


def _parse_bool(value: Optional[str]) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def _parse_dotenv_file(path: Path) -> dict[str, str]:
    """Lee un archivo .env simple sin requerir dependencias externas."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values

    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_val = line.split("=", 1)
        key = key.strip()
        val = raw_val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in {"'", '"'}:
            val = val[1:-1]
        if key:
            values[key] = val
    return values


def _discover_env_values(env_file: Optional[Path] = None) -> dict[str, str]:
    """Combina variables del archivo .env descubierto con os.environ (os.environ tiene prioridad)."""
    candidates: list[Path] = []
    if env_file is not None:
        if not env_file.is_file():
            raise FileNotFoundError(f"No se encontró el archivo .env especificado: {env_file}")
        candidates.append(env_file)
    else:
        script_root = Path(__file__).resolve().parent.parent
        candidates.extend([
            Path.cwd() / ".env",
            Path.cwd() / "backend" / ".env",
            script_root / ".env",
            script_root / "backend" / ".env",
        ])

    merged: dict[str, str] = {}
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        for key, val in _parse_dotenv_file(resolved).items():
            merged.setdefault(key, val)

    merged.update(os.environ)
    return merged


@dataclass(frozen=True)
class SqlServerConfig:
    """Configuración validada de conexión a SQL Server."""

    server: str
    database: str
    user: str = ""
    password: str = ""
    domain: str = ""
    trusted_connection: bool = False
    timeout_seconds: int = 15
    driver: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.server.strip():
            raise ValueError("Falta configurar el servidor SQL Server (SQLSERVER_SERVER / COOPYA_DB_SERVER).")
        if not self.database.strip():
            raise ValueError("Falta configurar la base de datos (SQLSERVER_DATABASE / COOPYA_DB_NAME).")
        if self.timeout_seconds <= 0:
            raise ValueError("timeout_seconds debe ser mayor a 0.")
        if not self.trusted_connection and (not self.user.strip() or not self.password):
            raise ValueError(
                "Debe indicar usuario y contraseña (SQLSERVER_USER / SQLSERVER_PASSWORD o COOPYA_DB_*) "
                "o habilitar trusted_connection=True."
            )

    @classmethod
    def from_env(
        cls,
        *,
        env_file: Optional[Path] = None,
        server: Optional[str] = None,
        database: Optional[str] = None,
        user: Optional[str] = None,
        password: Optional[str] = None,
        domain: Optional[str] = None,
        trusted_connection: Optional[bool] = None,
        timeout_seconds: Optional[int] = None,
        driver: Optional[str] = None,
    ) -> "SqlServerConfig":
        """Construye la configuración desde CLI/parámetros > entorno > .env."""
        env = _discover_env_values(env_file)

        resolved_server = server or env.get("SQLSERVER_SERVER") or env.get("COOPYA_DB_SERVER") or ""
        resolved_database = database or env.get("SQLSERVER_DATABASE") or env.get("COOPYA_DB_NAME") or ""
        resolved_user = user if user is not None else (env.get("SQLSERVER_USER") or env.get("COOPYA_DB_USER") or "")
        resolved_password = (
            password if password is not None else (env.get("SQLSERVER_PASSWORD") or env.get("COOPYA_DB_PASSWORD") or "")
        )
        resolved_domain = (
            domain if domain is not None else (env.get("SQLSERVER_DOMAIN") or env.get("COOPYA_DB_DOMAIN") or "")
        )
        resolved_trusted = (
            trusted_connection
            if trusted_connection is not None
            else _parse_bool(env.get("SQLSERVER_TRUSTED_CONNECTION"))
        )
        raw_timeout = timeout_seconds or int(env.get("SQLSERVER_TIMEOUT", "15"))
        resolved_driver = driver or env.get("SQLSERVER_DRIVER") or None

        return cls(
            server=resolved_server.strip(),
            database=resolved_database.strip(),
            user=resolved_user.strip(),
            password=resolved_password,
            domain=resolved_domain.strip(),
            trusted_connection=resolved_trusted,
            timeout_seconds=raw_timeout,
            driver=resolved_driver,
        )


def detect_odbc_driver(preferred: Optional[str] = None) -> str:
    """Devuelve el mejor controlador ODBC de SQL Server disponible."""
    if pyodbc is None:
        raise RuntimeError(
            f"No se pudo importar pyodbc ({_PYODBC_IMPORT_ERROR}). Instálelo con: pip install pyodbc"
        )
    installed = pyodbc.drivers()
    if preferred:
        if preferred in installed:
            return preferred
        raise RuntimeError(f"El driver ODBC '{preferred}' no está instalado. Disponibles: {installed}")

    for candidate in PREFERRED_ODBC_DRIVERS:
        if candidate in installed:
            return candidate
    raise RuntimeError(
        f"No se encontró un controlador ODBC de SQL Server instalado. Disponibles: {installed}"
    )


def _to_json_safe(value: Any) -> Any:
    """Convierte tipos de SQL Server a tipos serializables en JSON."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


class SqlServerClient:
    """Cliente reutilizable y seguro para ejecutar consultas contra SQL Server."""

    def __init__(self, config: SqlServerConfig) -> None:
        self.config = config

    @classmethod
    def from_env(cls, **overrides: Any) -> "SqlServerClient":
        return cls(SqlServerConfig.from_env(**overrides))

    def _build_connection_string(self, driver: str, *, use_trusted: bool) -> str:
        parts = [
            f"DRIVER={{{driver}}}",
            f"SERVER={self.config.server}",
            f"DATABASE={self.config.database}",
            "TrustServerCertificate=yes",
            f"Connection Timeout={self.config.timeout_seconds}",
        ]
        if use_trusted:
            parts.append("Trusted_Connection=yes")
        else:
            uid = f"{self.config.domain}\\{self.config.user}" if self.config.domain else self.config.user
            parts.append(f"UID={uid}")
            parts.append(f"PWD={self.config.password}")
        return ";".join(parts) + ";"

    @contextmanager
    def connect(self, *, read_only: bool = True) -> Iterator[Any]:
        """Abre una conexión ODBC y garantiza cierre (y rollback en modo solo lectura)."""
        driver = detect_odbc_driver(self.config.driver)
        use_windows_impersonation = bool(
            self.config.domain and not self.config.trusted_connection and hasattr(ctypes, "windll")
        )

        if use_windows_impersonation:
            from ctypes import wintypes

            advapi32 = ctypes.windll.advapi32
            kernel32 = ctypes.windll.kernel32
            token = wintypes.HANDLE()
            ok = advapi32.LogonUserW(
                self.config.user, self.config.domain, self.config.password, 9, 0, ctypes.byref(token)
            )
            if not ok:
                raise RuntimeError(
                    f"Fallo al autenticar en dominio {self.config.domain}\\{self.config.user}. "
                    f"WinError={kernel32.GetLastError()}"
                )
            try:
                advapi32.ImpersonateLoggedOnUser(token)
                conn_str = self._build_connection_string(driver, use_trusted=True)
                conn = pyodbc.connect(conn_str, autocommit=False)
                try:
                    yield conn
                finally:
                    if read_only:
                        conn.rollback()
                    conn.close()
            finally:
                advapi32.RevertToSelf()
                kernel32.CloseHandle(token)
            return

        conn_str = self._build_connection_string(driver, use_trusted=self.config.trusted_connection)
        conn = pyodbc.connect(conn_str, autocommit=False)
        try:
            yield conn
        finally:
            if read_only:
                conn.rollback()
            conn.close()

    def query(
        self,
        sql: str,
        params: Sequence[Any] = (),
        *,
        limit: Optional[int] = None,
        allow_write: bool = False,
    ) -> list[dict[str, Any]]:
        """Ejecuta una consulta y devuelve las filas como diccionarios."""
        if not allow_write:
            assert_read_only_sql(sql)

        with self.connect(read_only=not allow_write) as conn:
            cursor = conn.cursor()
            cursor.execute(sql, tuple(params))

            if cursor.description is None:
                affected = cursor.rowcount
                if allow_write:
                    conn.commit()
                return [{"filas_afectadas": affected}]

            columns = [col[0] or f"col_{idx}" for idx, col in enumerate(cursor.description, start=1)]
            raw_rows = cursor.fetchmany(limit) if (limit and limit > 0) else cursor.fetchall()
            if allow_write:
                conn.commit()

            return [
                {col_name: _to_json_safe(val) for col_name, val in zip(columns, row)}
                for row in raw_rows
            ]

    def ping(self) -> dict[str, Any]:
        """Verifica la conexión y devuelve metadatos del servidor."""
        driver = detect_odbc_driver(self.config.driver)
        rows = self.query(
            "SELECT @@SERVERNAME AS servidor, DB_NAME() AS base_datos, "
            "SUSER_SNAME() AS usuario, @@VERSION AS version_sql"
        )
        info = dict(rows[0]) if rows else {}
        info["driver_odbc"] = driver
        info["host_configurado"] = self.config.server
        return info

    def list_databases(self) -> list[dict[str, Any]]:
        return self.query(
            "SELECT name AS base_datos, state_desc AS estado, recovery_model_desc AS recovery "
            "FROM sys.databases ORDER BY name"
        )

    def list_tables(
        self, *, schema: Optional[str] = None, search: Optional[str] = None
    ) -> list[dict[str, Any]]:
        clauses = ["1=1"]
        params: list[Any] = []
        if schema:
            clauses.append("TABLE_SCHEMA = ?")
            params.append(schema)
        if search:
            clauses.append("TABLE_NAME LIKE ?")
            params.append(f"%{search}%")
        sql = (
            "SELECT TABLE_SCHEMA AS esquema, TABLE_NAME AS nombre, TABLE_TYPE AS tipo "
            f"FROM INFORMATION_SCHEMA.TABLES WHERE {' AND '.join(clauses)} "
            "ORDER BY TABLE_SCHEMA, TABLE_TYPE, TABLE_NAME"
        )
        return self.query(sql, params=params)

    def describe_table(self, table_name: str) -> list[dict[str, Any]]:
        if "." in table_name:
            schema, table = table_name.split(".", 1)
        else:
            schema, table = "dbo", table_name
        sql = """
            SELECT
                c.ORDINAL_POSITION AS pos,
                c.COLUMN_NAME AS columna,
                c.DATA_TYPE AS tipo,
                c.CHARACTER_MAXIMUM_LENGTH AS max_len,
                c.NUMERIC_PRECISION AS prec,
                c.NUMERIC_SCALE AS escala,
                c.IS_NULLABLE AS nullable,
                c.COLUMN_DEFAULT AS valor_defecto,
                CASE WHEN pk.COLUMN_NAME IS NOT NULL THEN 'SI' ELSE '' END AS es_pk
            FROM INFORMATION_SCHEMA.COLUMNS c
            LEFT JOIN (
                SELECT ku.TABLE_SCHEMA, ku.TABLE_NAME, ku.COLUMN_NAME
                FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS tc
                JOIN INFORMATION_SCHEMA.KEY_COLUMN_USAGE ku
                    ON tc.CONSTRAINT_NAME = ku.CONSTRAINT_NAME
                   AND tc.TABLE_SCHEMA = ku.TABLE_SCHEMA
                WHERE tc.CONSTRAINT_TYPE = 'PRIMARY KEY'
            ) pk
              ON pk.TABLE_SCHEMA = c.TABLE_SCHEMA
             AND pk.TABLE_NAME = c.TABLE_NAME
             AND pk.COLUMN_NAME = c.COLUMN_NAME
            WHERE c.TABLE_SCHEMA = ? AND c.TABLE_NAME = ?
            ORDER BY c.ORDINAL_POSITION
        """
        return self.query(sql, params=(schema.strip("[]"), table.strip("[]")))

    def get_object_definition(self, object_name: str) -> str:
        rows = self.query(
            "SELECT OBJECT_DEFINITION(OBJECT_ID(?)) AS definicion",
            params=(object_name,),
        )
        definition = rows[0].get("definicion") if rows else None
        if not definition:
            raise LookupError(f"No se encontró definición para el objeto '{object_name}'.")
        return str(definition)


def _format_table(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return "(0 filas)"
    headers = list(rows[0].keys())
    str_rows = [["" if r.get(h) is None else str(r.get(h)) for h in headers] for r in rows]
    widths = [
        min(60, max(len(h), *(len(row[idx]) for row in str_rows)))
        for idx, h in enumerate(headers)
    ]

    def _clip(text: str, width: int) -> str:
        flat = text.replace("\r", " ").replace("\n", " ")
        return flat if len(flat) <= width else flat[: max(1, width - 1)] + "…"

    lines = [
        " | ".join(_clip(h, widths[i]).ljust(widths[i]) for i, h in enumerate(headers)),
        "-+-".join("-" * w for w in widths),
    ]
    for row in str_rows:
        lines.append(" | ".join(_clip(row[i], widths[i]).ljust(widths[i]) for i in range(len(headers))))
    return "\n".join(lines)


def _format_csv(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return ""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().rstrip("\r\n")


def _emit_rows(rows: Sequence[Mapping[str, Any]], output_format: str) -> None:
    if output_format == "json":
        print(json.dumps(list(rows), ensure_ascii=False, indent=2))
    elif output_format == "csv":
        print(_format_csv(rows))
    else:
        print(_format_table(rows))


def _build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Conector CLI portable para consultar SQL Server (solo lectura por defecto)."
    )
    conn_group = parser.add_argument_group("Conexión")
    conn_group.add_argument("--env-file", type=Path, default=None, help="Ruta opcional a un archivo .env")
    conn_group.add_argument("--server", default=None, help="Host o instancia SQL Server (ej. 10.16.1.13)")
    conn_group.add_argument("--database", default=None, help="Base de datos (ej. CoopYaBeta, CoopYaProd)")
    conn_group.add_argument("--user", default=None, help="Usuario SQL o de dominio")
    conn_group.add_argument("--password", default=None, help="Contraseña")
    conn_group.add_argument("--domain", default=None, help="Dominio Windows para impersonación")
    conn_group.add_argument("--trusted", action="store_true", default=None, help="Usar Trusted_Connection=yes")
    conn_group.add_argument("--driver", default=None, help="Nombre exacto del driver ODBC")
    conn_group.add_argument("--timeout", type=int, default=None, help="Timeout de conexión en segundos")

    action_group = parser.add_mutually_exclusive_group(required=True)
    action_group.add_argument("--test", action="store_true", help="Prueba la conexión e imprime datos del servidor")
    action_group.add_argument("--databases", action="store_true", help="Lista las bases de datos del servidor")
    action_group.add_argument("--tables", action="store_true", help="Lista tablas y vistas de la base actual")
    action_group.add_argument("--describe", metavar="TABLA", help="Muestra columnas y PK de [esquema.]tabla")
    action_group.add_argument("--sp", metavar="OBJETO", help="Muestra el SQL de un Stored Procedure o Vista")
    action_group.add_argument("--query", metavar="SQL", help="Ejecuta una consulta SQL directa")
    action_group.add_argument("--file", type=Path, metavar="RUTA.sql", help="Ejecuta un archivo .sql")

    opt_group = parser.add_argument_group("Salida y seguridad")
    opt_group.add_argument("--schema", default=None, help="Filtra --tables por esquema (ej. dbo)")
    opt_group.add_argument("--search", default=None, help="Filtra --tables por subcadena en el nombre")
    opt_group.add_argument("--limit", type=int, default=200, help="Máximo de filas a devolver (0 = sin límite)")
    opt_group.add_argument("--format", choices=("table", "json", "csv"), default="table", help="Formato de salida")
    opt_group.add_argument(
        "--allow-write",
        action="store_true",
        help="Deshabilita el bloqueo de solo lectura (usar con extrema precaución)",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_arg_parser()
    args = parser.parse_args(argv)

    try:
        client = SqlServerClient.from_env(
            env_file=args.env_file,
            server=args.server,
            database=args.database,
            user=args.user,
            password=args.password,
            domain=args.domain,
            trusted_connection=args.trusted,
            timeout_seconds=args.timeout,
            driver=args.driver,
        )

        if args.test:
            _emit_rows([client.ping()], args.format)
        elif args.databases:
            _emit_rows(client.list_databases(), args.format)
        elif args.tables:
            _emit_rows(client.list_tables(schema=args.schema, search=args.search), args.format)
        elif args.describe:
            _emit_rows(client.describe_table(args.describe), args.format)
        elif args.sp:
            print(client.get_object_definition(args.sp))
        else:
            sql_text = args.query if args.query is not None else args.file.read_text(encoding="utf-8")
            rows = client.query(sql_text, limit=args.limit, allow_write=args.allow_write)
            _emit_rows(rows, args.format)
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
