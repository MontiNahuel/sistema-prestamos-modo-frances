from datetime import date, timedelta
import logging
from typing import Callable, Dict, List, Optional
from fastapi import HTTPException, status
from app.integrations.coopya_db_client import coopya_db_client
from app.integrations.oracle_client import oracle_client
from app.features.filtros_masivos.schemas import (
    BuscarPorFechaAltaResponse,
    CampoFechaOracle,
    FuenteBusquedaAltas,
    PersonaFechaAltaItem,
    PersonaListaItem,
    TipoOrganismoItem,
)

logger = logging.getLogger(__name__)

_MAX_MUESTRA = 200


def listar_tipos_organismo() -> List[TipoOrganismoItem]:
    """Lista el catálogo dbo.TipoOrganismos desde CoopYa SQL (solo lectura)."""
    sql = "SELECT Id, Nombre, Activo FROM dbo.TipoOrganismos ORDER BY Nombre, Id"
    try:
        with coopya_db_client._connection() as conn:
            if conn is None:
                raise RuntimeError("La conexión a CoopYa SQL está deshabilitada.")
            cursor = conn.cursor()
            cursor.execute(sql)
            return [
                TipoOrganismoItem(
                    id=int(row[0]),
                    nombre=str(row[1] or "").strip(),
                    activo=bool(row[2]),
                )
                for row in cursor.fetchall()
            ]
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Error consultando dbo.TipoOrganismos en CoopYa SQL")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo consultar el catálogo de Tipos de Organismo en CoopYa SQL.",
        ) from exc


def _buscar_en_coopya_persona(
    fecha_desde: date,
    fecha_hasta: date,
    tipos_limpios: List[int],
    **_kwargs,
) -> BuscarPorFechaAltaResponse:
    """Consulta personas en dbo.Personas por rango inclusivo de FechaAlta y Tipo."""
    hasta_exclusivo = fecha_hasta + timedelta(days=1)

    condiciones = ["p.FechaAlta >= ?", "p.FechaAlta < ?"]
    params: list = [fecha_desde, hasta_exclusivo]

    if tipos_limpios:
        placeholders = ",".join("?" for _ in tipos_limpios)
        condiciones.append(f"p.Tipo IN ({placeholders})")
        params.extend(tipos_limpios)

    sql = f"""
        SELECT
            p.Id,
            p.Apellido,
            p.Nombre,
            p.NumeroDoc,
            p.Estado,
            CONVERT(char(10), p.FechaAlta, 23) AS FechaAlta,
            p.Tipo,
            t.Nombre AS TipoNombre
        FROM dbo.Personas p
        LEFT JOIN dbo.TipoOrganismos t ON t.Id = p.Tipo
        WHERE {" AND ".join(condiciones)}
        ORDER BY p.FechaAlta DESC, p.Id DESC
    """

    try:
        with coopya_db_client._connection() as conn:
            if conn is None:
                raise RuntimeError("La conexión a CoopYa SQL está deshabilitada.")
            cursor = conn.cursor()
            cursor.execute(sql, params)
            rows = cursor.fetchall()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Error consultando dbo.Personas por FechaAlta en CoopYa SQL")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo consultar personas por fecha de alta en CoopYa SQL.",
        ) from exc

    id_personas: List[int] = []
    muestra: List[PersonaFechaAltaItem] = []
    activas = 0
    inactivas = 0

    for row in rows:
        pid = int(row[0])
        es_activa = row[4] == 1
        if es_activa:
            activas += 1
        else:
            inactivas += 1
        id_personas.append(pid)

        if len(muestra) < _MAX_MUESTRA:
            muestra.append(
                PersonaFechaAltaItem(
                    id_persona=pid,
                    apellido=str(row[1]).strip() if row[1] is not None else None,
                    nombre=str(row[2]).strip() if row[2] is not None else None,
                    numero_doc=str(row[3]).strip() if row[3] is not None else None,
                    estado="ACTIVA" if es_activa else "INACTIVA",
                    fecha_alta=str(row[5]) if row[5] is not None else None,
                    tipo_id=int(row[6]) if row[6] is not None else None,
                    tipo_nombre=str(row[7]).strip() if row[7] is not None else None,
                )
            )

    return BuscarPorFechaAltaResponse(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tipo_ids=tipos_limpios,
        fuente="COOPYA_PERSONA",
        total=len(id_personas),
        activas=activas,
        inactivas=inactivas,
        id_personas=id_personas,
        muestra=muestra,
    )


def _consultar_coopya_existencia(
    id_personas: List[int],
) -> Dict[int, tuple[Optional[str], Optional[str], Optional[str], int, Optional[str], Optional[int], Optional[str]]]:
    """Verifica existencia y estado actual en dbo.Personas en lotes de 1000."""
    if not id_personas:
        return {}

    encontrados: Dict[int, tuple[Optional[str], Optional[str], Optional[str], int, Optional[str], Optional[int], Optional[str]]] = {}
    with coopya_db_client._connection() as conn:
        if conn is None:
            raise RuntimeError("La conexión a CoopYa SQL está deshabilitada.")
        cursor = conn.cursor()
        for i in range(0, len(id_personas), 1000):
            lote = id_personas[i : i + 1000]
            placeholders = ",".join("?" for _ in lote)
            cursor.execute(
                f"""
                SELECT
                    p.Id,
                    p.Apellido,
                    p.Nombre,
                    p.NumeroDoc,
                    p.Estado,
                    CONVERT(char(10), p.FechaAlta, 23),
                    p.Tipo,
                    t.Nombre
                FROM dbo.Personas p
                LEFT JOIN dbo.TipoOrganismos t ON t.Id = p.Tipo
                WHERE p.Id IN ({placeholders})
                """,
                lote,
            )
            for row in cursor.fetchall():
                encontrados[int(row[0])] = (
                    str(row[1]).strip() if row[1] is not None else None,
                    str(row[2]).strip() if row[2] is not None else None,
                    str(row[3]).strip() if row[3] is not None else None,
                    int(row[4]) if row[4] is not None else 0,
                    str(row[5]) if row[5] is not None else None,
                    int(row[6]) if row[6] is not None else None,
                    str(row[7]).strip() if row[7] is not None else None,
                )
    return encontrados


def _armar_sql_oracle(
    fecha_desde: date,
    fecha_hasta: date,
    tipos_limpios: List[int],
    campo_fecha_oracle: CampoFechaOracle,
    numero_cuota: Optional[int],
    solo_cuotas_activas: bool,
) -> tuple[str, dict]:
    hasta_exclusivo = fecha_hasta + timedelta(days=1)
    params: dict = {"fecha_desde": fecha_desde, "hasta_exclusivo": hasta_exclusivo}
    condiciones: list[str] = []

    if campo_fecha_oracle == "VENCIMIENTO_CUOTA":
        condiciones.extend(["pc.fechavto >= :fecha_desde", "pc.fechavto < :hasta_exclusivo"])
        if numero_cuota is not None:
            condiciones.append("pc.idcuota = :numero_cuota")
            params["numero_cuota"] = numero_cuota
        if solo_cuotas_activas:
            condiciones.extend(["pc.idestadocuota = 1", "pr.idestadoprestamo IN (14, 15)"])
        from_clause = """
            FROM prestaprod.prestamocuotas pc
            INNER JOIN prestaprod.prestamo pr
                ON pr.idprestamo = pc.idprestamo AND pr.idprestador = pc.idprestador
        """
        fecha_expr = "TO_CHAR(pc.fechavto, 'YYYY-MM-DD')"
        order_clause = "ORDER BY pc.fechavto DESC, pr.idprestamo DESC, pc.idcuota ASC"
    else:
        condiciones.extend(["pr.fechaalta >= :fecha_desde", "pr.fechaalta < :hasta_exclusivo"])
        if solo_cuotas_activas:
            condiciones.append("pr.idestadoprestamo IN (14, 15)")
        from_clause = "FROM prestaprod.prestamo pr"
        fecha_expr = "TO_CHAR(pr.fechaalta, 'YYYY-MM-DD')"
        order_clause = "ORDER BY pr.fechaalta DESC, pr.idprestamo DESC"

    if tipos_limpios:
        bind_names = []
        for idx, tid in enumerate(tipos_limpios):
            key = f"tipo_{idx}"
            bind_names.append(f":{key}")
            params[key] = tid
        condiciones.append(f"pr.idtipoprestamo IN ({','.join(bind_names)})")

    sql_oracle = f"""
        SELECT
            per.idpersona,
            per.apellido,
            per.nombre,
            per.documento_nro,
            {fecha_expr} AS fecha_ref,
            pr.idtipoprestamo,
            tp.descripcion AS tipo_nombre
        {from_clause}
        INNER JOIN prestaprod.persona per ON per.idpersona = pr.idpersona
        LEFT JOIN prestaprod.tipoprestamo tp ON tp.idtipoprestamo = pr.idtipoprestamo
        WHERE {" AND ".join(condiciones)}
        {order_clause}
    """
    return sql_oracle, params


def _buscar_en_oracle_prestamo(
    fecha_desde: date,
    fecha_hasta: date,
    tipos_limpios: List[int],
    campo_fecha_oracle: CampoFechaOracle = "VENCIMIENTO_CUOTA",
    numero_cuota: Optional[int] = None,
    solo_cuotas_activas: bool = True,
) -> BuscarPorFechaAltaResponse:
    """
    Consulta préstamos/cuotas en Oracle y cruza sus idpersona contra CoopYa SQL
    para separar sincronizadas de faltantes.
    """
    if not oracle_client.enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La conexión a Oracle no está habilitada en este entorno.",
        )

    sql_oracle, params = _armar_sql_oracle(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tipos_limpios=tipos_limpios,
        campo_fecha_oracle=campo_fecha_oracle,
        numero_cuota=numero_cuota,
        solo_cuotas_activas=solo_cuotas_activas,
    )

    try:
        with oracle_client.cursor_consulta(sql_oracle, params=params, timeout_ms=20000) as cur:
            raw_rows = cur.fetchall()
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Error consultando prestaprod.prestamo en Oracle")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudieron consultar préstamos por fecha de alta en Oracle.",
        ) from exc

    vistos: set[int] = set()
    ordenados_oracle: List[tuple[int, Optional[str], Optional[str], Optional[str], Optional[str], Optional[int], Optional[str]]] = []
    for row in raw_rows:
        pid = int(row[0])
        if pid in vistos:
            continue
        vistos.add(pid)
        ordenados_oracle.append((
            pid,
            str(row[1]).strip() if row[1] is not None else None,
            str(row[2]).strip() if row[2] is not None else None,
            str(row[3]).strip() if row[3] is not None else None,
            str(row[4]).strip() if row[4] is not None else None,
            int(row[5]) if row[5] is not None else None,
            str(row[6]).strip() if row[6] is not None else None,
        ))

    try:
        en_coopya = _consultar_coopya_existencia([item[0] for item in ordenados_oracle])
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Error verificando existencia en CoopYa SQL para préstamos de Oracle")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No se pudo verificar existencia de personas en CoopYa SQL.",
        ) from exc

    id_personas: List[int] = []
    muestra: List[PersonaFechaAltaItem] = []
    activas = 0
    inactivas = 0
    id_no_sinc: List[int] = []
    muestra_no_sinc: List[PersonaFechaAltaItem] = []

    for pid, ap, nom, doc, fecha_pr, tipo_id, tipo_nom in ordenados_oracle:
        info = en_coopya.get(pid)
        if info is None:
            id_no_sinc.append(pid)
            if len(muestra_no_sinc) < _MAX_MUESTRA:
                muestra_no_sinc.append(
                    PersonaFechaAltaItem(
                        id_persona=pid,
                        apellido=ap,
                        nombre=nom,
                        numero_doc=doc,
                        estado="NO_SINCRONIZADA",
                        fecha_alta=fecha_pr,
                        tipo_id=tipo_id,
                        tipo_nombre=tipo_nom,
                    )
                )
            continue

        cy_ap, cy_nom, cy_doc, cy_estado, _cy_falta, cy_tipo_id, cy_tipo_nom = info
        es_activa = cy_estado == 1
        if es_activa:
            activas += 1
        else:
            inactivas += 1
        id_personas.append(pid)
        if len(muestra) < _MAX_MUESTRA:
            muestra.append(
                PersonaFechaAltaItem(
                    id_persona=pid,
                    apellido=cy_ap or ap,
                    nombre=cy_nom or nom,
                    numero_doc=cy_doc or doc,
                    estado="ACTIVA" if es_activa else "INACTIVA",
                    fecha_alta=fecha_pr,
                    tipo_id=cy_tipo_id if cy_tipo_id is not None else tipo_id,
                    tipo_nombre=cy_tipo_nom or tipo_nom,
                )
            )

    return BuscarPorFechaAltaResponse(
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        tipo_ids=tipos_limpios,
        fuente="ORACLE_PRESTAMO",
        campo_fecha_oracle=campo_fecha_oracle,
        numero_cuota=numero_cuota,
        total=len(id_personas),
        activas=activas,
        inactivas=inactivas,
        id_personas=id_personas,
        muestra=muestra,
        no_sincronizadas=len(id_no_sinc),
        id_personas_no_sincronizadas=id_no_sinc,
        muestra_no_sincronizadas=muestra_no_sinc,
    )


_FUENTE_PROVIDERS: Dict[
    FuenteBusquedaAltas,
    Callable[..., BuscarPorFechaAltaResponse],
] = {
    "COOPYA_PERSONA": _buscar_en_coopya_persona,
    "ORACLE_PRESTAMO": _buscar_en_oracle_prestamo,
}


def buscar_personas_por_fecha_alta(
    fecha_desde: date,
    fecha_hasta: date,
    tipo_ids: Optional[List[int]] = None,
    fuente: FuenteBusquedaAltas = "COOPYA_PERSONA",
    campo_fecha_oracle: CampoFechaOracle = "VENCIMIENTO_CUOTA",
    numero_cuota: Optional[int] = None,
    solo_cuotas_activas: bool = True,
) -> BuscarPorFechaAltaResponse:
    """
    Busca personas por rango de fecha y filtro opcional de Tipo de Organismo
    delegando en el proveedor correspondiente (CoopYa Persona u Oracle Préstamo).
    """
    tipos_limpios = list(dict.fromkeys(tipo_ids or []))
    provider = _FUENTE_PROVIDERS[fuente]
    return provider(
        fecha_desde,
        fecha_hasta,
        tipos_limpios,
        campo_fecha_oracle=campo_fecha_oracle,
        numero_cuota=numero_cuota,
        solo_cuotas_activas=solo_cuotas_activas,
    )


def enriquecer_personas_por_ids(
    id_personas: List[int],
) -> tuple[List[PersonaListaItem], int, int]:
    """
    Completa Apellido, Nombre, DNI y Estado desde dbo.Personas (solo lectura)
    en lotes de 1000 para respetar el límite de parámetros de SQL Server.
    """
    if not id_personas:
        return [], 0, 0

    detalles: dict[int, tuple[Optional[str], Optional[str], Optional[str], int]] = {}
    try:
        with coopya_db_client._connection() as conn:
            if conn is not None:
                cursor = conn.cursor()
                for i in range(0, len(id_personas), 1000):
                    lote = id_personas[i : i + 1000]
                    placeholders = ",".join("?" for _ in lote)
                    cursor.execute(
                        f"SELECT Id, Apellido, Nombre, NumeroDoc, Estado "
                        f"FROM dbo.Personas WHERE Id IN ({placeholders})",
                        lote,
                    )
                    for row in cursor.fetchall():
                        detalles[int(row[0])] = (
                            str(row[1]).strip() if row[1] is not None else None,
                            str(row[2]).strip() if row[2] is not None else None,
                            str(row[3]).strip() if row[3] is not None else None,
                            int(row[4]) if row[4] is not None else 0,
                        )
    except Exception:
        logger.warning(
            "No se pudo enriquecer detalle de personas desde CoopYa SQL; se devuelven solo IDs.",
            exc_info=True,
        )

    items: List[PersonaListaItem] = []
    activas = 0
    inactivas = 0
    for pid in id_personas:
        info = detalles.get(pid)
        if info is None:
            estado = "INEXISTENTE" if detalles else "DESCONOCIDO"
            items.append(PersonaListaItem(id_persona=pid, estado=estado))
            continue
        apellido, nombre, doc, estado_num = info
        es_activa = estado_num == 1
        if es_activa:
            activas += 1
        else:
            inactivas += 1
        items.append(
            PersonaListaItem(
                id_persona=pid,
                apellido=apellido,
                nombre=nombre,
                numero_doc=doc,
                estado="ACTIVA" if es_activa else "INACTIVA",
            )
        )
    return items, activas, inactivas
