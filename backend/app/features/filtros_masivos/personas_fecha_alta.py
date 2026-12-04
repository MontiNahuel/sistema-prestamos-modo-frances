from datetime import date, timedelta
import logging
from typing import List, Optional
from fastapi import HTTPException, status
from app.integrations.coopya_db_client import coopya_db_client
from app.features.filtros_masivos.schemas import (
    BuscarPorFechaAltaResponse,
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


def buscar_personas_por_fecha_alta(
    fecha_desde: date,
    fecha_hasta: date,
    tipo_ids: Optional[List[int]] = None,
) -> BuscarPorFechaAltaResponse:
    """
    Consulta personas (activas y no activas) en dbo.Personas por rango inclusivo de FechaAlta
    y filtro opcional de Tipo de Organismo (p.Tipo). Solo lectura.
    """
    tipos_limpios = list(dict.fromkeys(tipo_ids or []))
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
        total=len(id_personas),
        activas=activas,
        inactivas=inactivas,
        id_personas=id_personas,
        muestra=muestra,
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
