import re
from typing import Dict, List, Tuple
from fastapi import HTTPException, status

from app.features.filtros_masivos.xlsx_utils import extraer_columna_de_archivo
from app.features.reportes_extra.amsesa_personas_schemas import (
    AmsesaBuscarPersonasRequest,
    AmsesaBuscarPersonasResponse,
    AmsesaNoEncontradoItem,
    AmsesaPersonaItem,
    AmsesaResumen,
    ModoBusquedaAmsesa,
    ParsearExcelAmsesaResponse,
)
from app.integrations.oracle_client import oracle_client

_BATCH_ORACLE = 900
_TIMEOUT_ORACLE_MS = 60_000


def _normalizar_numero_entero(raw: str) -> str | None:
    texto = raw.strip().replace(".", "").replace(" ", "")
    if not texto:
        return None
    if re.fullmatch(r"\d+", texto):
        n = int(texto)
        return str(n) if n > 0 else None
    if re.fullmatch(r"\d+\.0+", texto):
        n = int(texto.split(".", 1)[0])
        return str(n) if n > 0 else None
    return None


def parsear_archivo_amsesa(
    contenido: bytes,
    nombre_archivo: str,
    modo: ModoBusquedaAmsesa,
) -> ParsearExcelAmsesaResponse:
    columna_req = "documento_nro" if modo == "documento_nro" else "idsocio"
    try:
        pares = extraer_columna_de_archivo(contenido, nombre_archivo, columna_req)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    vistos: set[str] = set()
    unicos: List[str] = []
    duplicados = 0
    invalidas: List[str] = []

    for num_fila, raw in pares:
        norm = _normalizar_numero_entero(raw)
        if norm is None:
            if len(invalidas) < 25:
                invalidas.append(f"Fila {num_fila}: '{raw}'")
            continue
        if norm in vistos:
            duplicados += 1
        else:
            vistos.add(norm)
            unicos.append(norm)

    if not unicos:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"El archivo no contiene ningún valor numérico válido en la columna '{columna_req}'.",
        )

    return ParsearExcelAmsesaResponse(
        archivo=nombre_archivo,
        modo=modo,
        columna_requerida=columna_req,
        total_filas_validas=len(unicos) + duplicados,
        valores_unicos=unicos,
        duplicados_en_archivo=duplicados,
        filas_invalidas=invalidas,
    )


class AmsesaPersonasService:
    """Consulta personas en prestaprod.persona (y cooprod.socio para idsocio) en modo solo lectura."""

    def __init__(self, oracle=None):
        self.oracle = oracle or oracle_client

    def _consultar_lote_oracle(
        self, modo: ModoBusquedaAmsesa, lote_nums: List[int]
    ) -> List[Tuple]:
        placeholders = ", ".join(f":p{i}" for i in range(len(lote_nums)))
        params = {f"p{i}": val for i, val in enumerate(lote_nums)}

        if modo == "idsocio":
            sql = f"""
                SELECT
                    TO_CHAR(s.idsocio) AS clave_buscada,
                    per.idpersona,
                    s.idsocio,
                    TRIM(TO_CHAR(per.documento_nro)) AS documento_nro,
                    TRIM(TO_CHAR(per.cuil)) AS cuil,
                    TRIM(per.apellido) AS apellido,
                    TRIM(per.nombre) AS nombre,
                    TO_CHAR(per.fechanacimiento, 'YYYY-MM-DD') AS fechanacimiento,
                    TO_CHAR(per.fechaalta, 'YYYY-MM-DD') AS fechaalta,
                    TO_CHAR(per.fechabaja, 'YYYY-MM-DD') AS fechabaja,
                    per.idestadopersona,
                    TRIM(per.mail) AS mail,
                    TRIM(per.telefono_nro) AS telefono_nro
                FROM cooprod.socio s
                JOIN prestaprod.persona per ON per.idpersona = s.idpersona
                WHERE s.idsocio IN ({placeholders})
                ORDER BY s.idsocio, per.idpersona
            """
        else:
            sql = f"""
                SELECT
                    TRIM(TO_CHAR(per.documento_nro)) AS clave_buscada,
                    per.idpersona,
                    CAST(NULL AS NUMBER) AS idsocio,
                    TRIM(TO_CHAR(per.documento_nro)) AS documento_nro,
                    TRIM(TO_CHAR(per.cuil)) AS cuil,
                    TRIM(per.apellido) AS apellido,
                    TRIM(per.nombre) AS nombre,
                    TO_CHAR(per.fechanacimiento, 'YYYY-MM-DD') AS fechanacimiento,
                    TO_CHAR(per.fechaalta, 'YYYY-MM-DD') AS fechaalta,
                    TO_CHAR(per.fechabaja, 'YYYY-MM-DD') AS fechabaja,
                    per.idestadopersona,
                    TRIM(per.mail) AS mail,
                    TRIM(per.telefono_nro) AS telefono_nro
                FROM prestaprod.persona per
                WHERE per.documento_nro IN ({placeholders})
                ORDER BY per.documento_nro, per.idpersona
            """

        try:
            _, filas = self.oracle.ejecutar_consulta(
                sql, params, timeout_ms=_TIMEOUT_ORACLE_MS
            )
            return filas
        except RuntimeError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=str(exc),
            ) from exc

    def buscar(self, req: AmsesaBuscarPersonasRequest) -> AmsesaBuscarPersonasResponse:
        nums_por_clave: Dict[str, int] = {}
        invalidos: List[str] = []

        for val in req.valores:
            norm = _normalizar_numero_entero(val)
            if norm is None:
                invalidos.append(val)
            else:
                nums_por_clave[norm] = int(norm)

        claves_validas = list(nums_por_clave.keys())
        agrupados: Dict[str, List[AmsesaPersonaItem]] = {}

        for i in range(0, len(claves_validas), _BATCH_ORACLE):
            lote_claves = claves_validas[i : i + _BATCH_ORACLE]
            lote_nums = [nums_por_clave[c] for c in lote_claves]
            filas = self._consultar_lote_oracle(req.modo, lote_nums)
            for row in filas:
                clave = str(row[0]).strip()
                item = AmsesaPersonaItem(
                    valor_buscado=clave,
                    id_persona=int(row[1]),
                    idsocio=int(row[2]) if row[2] is not None else None,
                    documento_nro=str(row[3]).strip() if row[3] is not None else None,
                    cuil=str(row[4]).strip() if row[4] is not None else None,
                    apellido=str(row[5]).strip() if row[5] is not None else None,
                    nombre=str(row[6]).strip() if row[6] is not None else None,
                    fechanacimiento=str(row[7]) if row[7] is not None else None,
                    fechaalta=str(row[8]) if row[8] is not None else None,
                    fechabaja=str(row[9]) if row[9] is not None else None,
                    idestadopersona=int(row[10]) if row[10] is not None else None,
                    mail=str(row[11]).strip() if row[11] is not None else None,
                    telefono_nro=str(row[12]).strip() if row[12] is not None else None,
                )
                agrupados.setdefault(clave, []).append(item)

        normales: List[AmsesaPersonaItem] = []
        repetidos: List[AmsesaPersonaItem] = []
        repetidos_claves = 0
        no_encontrados: List[AmsesaNoEncontradoItem] = [
            AmsesaNoEncontradoItem(
                valor_buscado=v,
                motivo="Valor no numérico inválido.",
            )
            for v in invalidos
        ]

        motivo_faltante = (
            "No existe en cooprod.socio / prestaprod.persona."
            if req.modo == "idsocio"
            else "No existe en prestaprod.persona."
        )

        for clave in claves_validas:
            coincidencias = agrupados.get(clave, [])
            if len(coincidencias) == 0:
                no_encontrados.append(
                    AmsesaNoEncontradoItem(valor_buscado=clave, motivo=motivo_faltante)
                )
            elif len(coincidencias) == 1:
                normales.append(coincidencias[0])
            else:
                repetidos_claves += 1
                repetidos.extend(coincidencias)

        resumen = AmsesaResumen(
            total_buscados=len(req.valores),
            normales_filas=len(normales),
            repetidos_filas=len(repetidos),
            repetidos_claves=repetidos_claves,
            no_encontrados=len(no_encontrados),
        )
        return AmsesaBuscarPersonasResponse(
            modo=req.modo,
            resumen=resumen,
            normales=normales,
            repetidos=repetidos,
            no_encontrados=no_encontrados,
        )
