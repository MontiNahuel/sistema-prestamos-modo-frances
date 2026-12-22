from collections import Counter, defaultdict
import io
from typing import Any, Dict, Iterable, List, Optional, Tuple
from fastapi import HTTPException, status
import xlsxwriter
from app.integrations.coopya_db_client import coopya_db_client
from app.integrations.oracle_client import oracle_client

COLUMNAS_EXCEL_PERSONAS: Tuple[str, ...] = (
    "IdPersona", "NroSocio", "TipoDoc", "NumeroDoc", "Sexo", "Apellido", "Nombre", "FechaNac",
    "TipoCuit", "Cuil", "NroEnte", "Estado", "Razon", "FechaAlta", "FechaBaja", "Tipo",
    "Organismo", "TipoJub", "Remuneracion", "CodigoAsentamiento", "Calle", "NumeroCalle",
    "Piso", "Dpto", "CP", "Mail", "Observaciones", "PlanId_CuotaSocial", "FechaAsociado",
    "PlanId_ServEsp", "FechaServicio", "PlanId_Asistodo", "FechaServicioAsistodo",
    "CapitalSocial", "Tel1_Tipo", "Tel1_CodArea", "Tel1_Numero", "Tel2_Tipo", "Tel2_CodArea",
    "Tel2_Numero", "Medio1_Tipo", "Medio1_Valor", "Medio1_Banco", "Medio1_Predeterminado",
    "Medio2_Tipo", "Medio2_Valor", "Medio2_Banco", "Medio2_Predeterminado",
)

_COLUMNAS_TEXTO = frozenset({
    "NumeroDoc", "FechaNac", "Cuil", "NroEnte", "FechaAlta", "FechaBaja",
    "CodigoAsentamiento", "Calle", "NumeroCalle", "Piso", "Dpto", "CP", "Mail",
    "Observaciones", "FechaAsociado", "FechaServicio", "FechaServicioAsistodo",
    "Tel1_CodArea", "Tel1_Numero", "Tel2_CodArea", "Tel2_Numero", "Medio1_Valor", "Medio2_Valor",
})

_BATCH_ORACLE = 500


def _limpiar_str(valor: Any) -> Optional[str]:
    if valor is None:
        return None
    texto = str(valor).strip()
    return texto if texto else None


def _formatear_fecha(valor: Any) -> Optional[str]:
    if valor is None:
        return None
    if hasattr(valor, "strftime"):
        return valor.strftime("%Y-%m-%d")
    texto = str(valor).strip()
    return texto[:10] if len(texto) >= 10 else (texto or None)


def _resolver_banco_por_cbu(cbu: Optional[str], bancos_por_codigo: Dict[str, int]) -> Optional[int]:
    if not cbu or len(cbu) != 22 or not cbu.isdigit():
        return None
    prefijo = cbu[:3].lstrip("0")
    return bancos_por_codigo.get(prefijo)


def construir_fila_persona_alta(
    persona: Dict[str, Any],
    prestamo: Dict[str, Any],
    bancos_por_codigo: Dict[str, int],
    codigos_asentamiento_por_cp: Dict[str, str],
) -> Dict[str, Any]:
    """Mapea un registro de Oracle (persona + préstamo) a las 48 columnas del importador CoopYa."""
    sexo_raw = _limpiar_str(persona.get("idsexo"))
    sexo = 1 if sexo_raw == "M" else (2 if sexo_raw == "F" else None)

    tipo_persona = persona.get("idtipopersona")
    tipo_jub = int(tipo_persona) if tipo_persona in (3, 4) else None

    cbu = _limpiar_str(prestamo.get("idnumerodescuento"))
    cbu_valido = cbu if (cbu and len(cbu) == 22 and cbu.isdigit()) else None
    banco_id = _resolver_banco_por_cbu(cbu_valido, bancos_por_codigo)

    cp = _limpiar_str(persona.get("idcodigopostal"))
    cod_asentamiento = codigos_asentamiento_por_cp.get(cp) if cp else None
    tel_num = _limpiar_str(persona.get("telefono_nro"))
    remuneracion = persona.get("remuneracion")

    return {
        "IdPersona": int(persona["idpersona"]),
        "NroSocio": None,
        "TipoDoc": int(persona.get("iddocumento_tipo") or 1),
        "NumeroDoc": _limpiar_str(persona.get("documento_nro")),
        "Sexo": sexo,
        "Apellido": _limpiar_str(persona.get("apellido")),
        "Nombre": _limpiar_str(persona.get("nombre")),
        "FechaNac": _formatear_fecha(persona.get("fechanacimiento")),
        "TipoCuit": 1,
        "Cuil": _limpiar_str(persona.get("cuil")),
        "NroEnte": _limpiar_str(persona.get("numeroente")),
        "Estado": int(persona.get("idestadopersona") or 1),
        "Razon": None,
        "FechaAlta": _formatear_fecha(persona.get("fechaalta")),
        "FechaBaja": None,
        "Tipo": int(prestamo["idtipoprestamo"]) if prestamo.get("idtipoprestamo") is not None else None,
        "Organismo": int(prestamo["idtipoente"]) if prestamo.get("idtipoente") is not None else None,
        "TipoJub": tipo_jub,
        "Remuneracion": round(float(remuneracion), 2) if remuneracion is not None else None,
        "CodigoAsentamiento": cod_asentamiento,
        "Calle": _limpiar_str(persona.get("calle")),
        "NumeroCalle": _limpiar_str(persona.get("calle_nro")),
        "Piso": _limpiar_str(persona.get("piso")),
        "Dpto": _limpiar_str(persona.get("depto")),
        "CP": cp,
        "Mail": _limpiar_str(persona.get("mail")),
        "Observaciones": None,
        "PlanId_CuotaSocial": 1,
        "FechaAsociado": None,
        "PlanId_ServEsp": int(prestamo["idtablaprestamo"]) if prestamo.get("idtablaprestamo") is not None else None,
        "FechaServicio": _formatear_fecha(prestamo.get("fechaalta")),
        "PlanId_Asistodo": None,
        "FechaServicioAsistodo": None,
        "CapitalSocial": 1,
        "Tel1_Tipo": 1 if tel_num else None,
        "Tel1_CodArea": _limpiar_str(persona.get("telefono_area")),
        "Tel1_Numero": tel_num,
        "Tel2_Tipo": None,
        "Tel2_CodArea": None,
        "Tel2_Numero": None,
        "Medio1_Tipo": 2 if cbu_valido else None,
        "Medio1_Valor": cbu_valido,
        "Medio1_Banco": banco_id,
        "Medio1_Predeterminado": 1 if cbu_valido else None,
        "Medio2_Tipo": None,
        "Medio2_Valor": None,
        "Medio2_Banco": None,
        "Medio2_Predeterminado": None,
    }


def _cargar_catalogos_coopya() -> Tuple[Dict[str, int], Dict[str, str], set[int]]:
    with coopya_db_client._connection() as conn:
        if conn is None:
            raise RuntimeError("La conexión a CoopYa SQL está deshabilitada.")
        cur = conn.cursor()

        cur.execute("SELECT Id, Codigo FROM dbo.TipoBancos WHERE Codigo IS NOT NULL")
        bancos = {
            str(row[1]).strip().lstrip("0"): int(row[0])
            for row in cur.fetchall()
            if str(row[1]).strip()
        }

        cur.execute("SELECT Id FROM dbo.TipoPlanesServicios")
        planes_serv = {int(row[0]) for row in cur.fetchall()}

        cur.execute(
            """
            SELECT TOP 5000 p.CP, l.codigo_asentamiento
            FROM dbo.Personas p
            INNER JOIN dbo.Localidades l ON l.Id = p.LocalidadId
            WHERE p.CP IS NOT NULL AND l.codigo_asentamiento IS NOT NULL
            ORDER BY p.Id DESC
            """
        )
        cp_counts: Dict[str, Counter[str]] = defaultdict(Counter)
        for cp, cod_asent in cur.fetchall():
            cp_limpio = str(cp).strip()
            cod_limpio = str(cod_asent).strip()
            if cp_limpio and cod_limpio:
                cp_counts[cp_limpio][cod_limpio] += 1
        cp_map = {cp: cnt.most_common(1)[0][0] for cp, cnt in cp_counts.items()}

    return bancos, cp_map, planes_serv


def _consultar_oracle_por_ids(id_personas: List[int]) -> Tuple[Dict[int, Dict[str, Any]], Dict[int, Dict[str, Any]]]:
    personas: Dict[int, Dict[str, Any]] = {}
    prestamos: Dict[int, Dict[str, Any]] = {}

    for i in range(0, len(id_personas), _BATCH_ORACLE):
        lote = id_personas[i : i + _BATCH_ORACLE]
        placeholders = ",".join(str(int(pid)) for pid in lote)

        sql_per = f"""
            SELECT
                idpersona, iddocumento_tipo, documento_nro, cuil, apellido, nombre,
                fechanacimiento, calle, calle_nro, piso, depto, idcodigopostal,
                idsexo, numeroente, idestadopersona, fechaalta, idtipopersona,
                telefono_area, telefono_nro, remuneracion, mail
            FROM prestaprod.persona
            WHERE idpersona IN ({placeholders})
        """
        with oracle_client.cursor_consulta(sql_per, timeout_ms=20000) as cur:
            cols = [d[0].lower() for d in cur.description]
            for row in cur.fetchall():
                d = dict(zip(cols, row))
                personas[int(d["idpersona"])] = d

        sql_pr = f"""
            SELECT
                idpersona, idprestamo, idtipoprestamo, idtipoente, idtablaprestamo,
                idnumerodescuento, fechaalta, plazo, importecuota, capital
            FROM prestaprod.prestamo
            WHERE idpersona IN ({placeholders})
            ORDER BY idpersona, fechaalta DESC, idprestamo DESC
        """
        with oracle_client.cursor_consulta(sql_pr, timeout_ms=20000) as cur:
            cols = [d[0].lower() for d in cur.description]
            for row in cur.fetchall():
                d = dict(zip(cols, row))
                pid = int(d["idpersona"])
                if pid not in prestamos:
                    prestamos[pid] = d

    return personas, prestamos


def renderizar_xlsx_altas(
    filas: Iterable[Dict[str, Any]],
    planes_pendientes: List[Dict[str, Any]] | None = None,
) -> bytes:
    """Genera el .xlsx en memoria con hoja 'Personas' lista para el importador CoopYa."""
    buffer = io.BytesIO()
    workbook = xlsxwriter.Workbook(buffer, {"in_memory": True})
    fmt_header = workbook.add_format({"bold": True, "bg_color": "#1F4E78", "font_color": "#FFFFFF", "align": "center"})
    fmt_text = workbook.add_format({"num_format": "@"})
    fmt_num_2 = workbook.add_format({"num_format": "0.00"})

    ws = workbook.add_worksheet("Personas")
    ws.freeze_panes(1, 1)
    for col_idx, col_name in enumerate(COLUMNAS_EXCEL_PERSONAS):
        ws.write(0, col_idx, col_name, fmt_header)

    for row_idx, fila in enumerate(filas, start=1):
        for col_idx, col_name in enumerate(COLUMNAS_EXCEL_PERSONAS):
            val = fila.get(col_name)
            if val is None:
                continue
            if col_name in _COLUMNAS_TEXTO:
                ws.write_string(row_idx, col_idx, str(val), fmt_text)
            elif col_name == "Remuneracion":
                ws.write_number(row_idx, col_idx, float(val), fmt_num_2)
            elif isinstance(val, (int, float)):
                ws.write_number(row_idx, col_idx, val)
            else:
                ws.write(row_idx, col_idx, val)

    if planes_pendientes:
        ws2 = workbook.add_worksheet("Planes_Pendientes")
        ws2.freeze_panes(1, 1)
        cols2 = list(planes_pendientes[0].keys())
        for c_idx, col_name in enumerate(cols2):
            ws2.write(0, c_idx, col_name, fmt_header)
        for r_idx, item in enumerate(planes_pendientes, start=1):
            for c_idx, col_name in enumerate(cols2):
                ws2.write(r_idx, c_idx, item.get(col_name))

    workbook.close()
    return buffer.getvalue()


def exportar_excel_altas_oracle(id_personas: List[int]) -> bytes:
    """Consulta Oracle + catálogos de CoopYa y genera el Excel de altas para las personas indicadas."""
    if not oracle_client.enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La conexión a Oracle no está habilitada en este entorno.",
        )

    try:
        bancos, cp_map, planes_serv = _cargar_catalogos_coopya()
        personas_ora, prestamos_ora = _consultar_oracle_por_ids(id_personas)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudieron obtener los datos desde Oracle/CoopYa para generar el Excel.",
        ) from exc

    filas: List[Dict[str, Any]] = []
    planes_pendientes: List[Dict[str, Any]] = []

    for pid in id_personas:
        per = personas_ora.get(pid)
        if not per:
            continue
        pr = prestamos_ora.get(pid, {})
        fila = construir_fila_persona_alta(per, pr, bancos, cp_map)
        filas.append(fila)

        plan_id = fila.get("PlanId_ServEsp")
        if plan_id is not None and plan_id not in planes_serv:
            planes_pendientes.append({
                "IdPersona": pid,
                "Documento": fila.get("NumeroDoc"),
                "Apellido": fila.get("Apellido"),
                "Nombre": fila.get("Nombre"),
                "Oracle_IdTablaPrestamo": plan_id,
                "Plazo": pr.get("plazo"),
                "ImporteCuota": float(pr["importecuota"]) if pr.get("importecuota") is not None else None,
                "Capital": float(pr["capital"]) if pr.get("capital") is not None else None,
                "FechaServicio": fila.get("FechaServicio"),
                "Tipo": fila.get("Tipo"),
                "Organismo": fila.get("Organismo"),
            })

    if not filas:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Ninguno de los IdPersona solicitados se encontró en Oracle.",
        )

    return renderizar_xlsx_altas(filas, planes_pendientes=planes_pendientes or None)
