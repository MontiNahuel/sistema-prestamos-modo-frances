from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from app.features.filtros_masivos.monolito_client import (
    MonolitoFiltrosMasivosClient,
    monolito_filtros_client,
)
from app.features.filtros_masivos.personas_fecha_alta import (
    enriquecer_personas_por_ids,
)
from app.features.filtros_masivos.schemas import (
    AgregarRegistrosRequest,
    AgregarRegistrosResponse,
    BancoFiltroMasivo,
    BuscarListasResponse,
    ListaActualResponse,
    ListaGuardadaItem,
    PersonaListaItem,
    ResumenListaActual,
    UsuarioListaGuardada,
    VersionPersonasResponse,
)
from app.features.filtros_masivos.xlsx_utils import (
    extraer_id_personas_de_archivo,
    generar_xlsx_id_personas,
)


def _unir_id_personas(
    base_ids: List[int],
    entrantes: List[int],
) -> Tuple[List[int], int, int, int]:
    """
    Une base_ids + entrantes preservando el orden y deduplicando.
    Retorna: (lista_final, duplicados_en_entrada, ya_existentes_en_base, nuevos_agregados).
    """
    base_unicos: List[int] = []
    base_set: set[int] = set()
    for pid in base_ids:
        if pid not in base_set:
            base_set.add(pid)
            base_unicos.append(pid)

    vistos_entrada: set[int] = set()
    duplicados_en_entrada = 0
    ya_existentes_en_base = 0
    nuevos: List[int] = []

    for pid in entrantes:
        if pid in vistos_entrada:
            duplicados_en_entrada += 1
            continue
        vistos_entrada.add(pid)
        if pid in base_set:
            ya_existentes_en_base += 1
        else:
            nuevos.append(pid)

    return base_unicos + nuevos, duplicados_en_entrada, ya_existentes_en_base, len(nuevos)


class FiltrosMasivosService:
    """Orquesta lectura y agregado de personas sobre listas masivas del monolito CoopYa."""

    def __init__(self, client: Optional[MonolitoFiltrosMasivosClient] = None):
        self.client = client or monolito_filtros_client

    async def obtener_lista_actual(
        self, token: str, banco: BancoFiltroMasivo
    ) -> ListaActualResponse:
        raw = await self.client.obtener_lista_actual(token=token, banco=banco)
        if not raw.get("success", False):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=raw.get("message") or f"CoopYa rechazó la consulta de {banco}.",
            )

        res = raw.get("resumen") or {}
        personas_raw = raw.get("data") or []
        personas = [
            PersonaListaItem(
                id_persona=int(p["idPersona"]),
                fecha=p.get("fecha"),
                apellido=p.get("apellido"),
                nombre=p.get("nombre"),
                numero_doc=str(p["numeroDoc"]) if p.get("numeroDoc") is not None else None,
                estado=str(p.get("estado") or "ACTIVA"),
            )
            for p in personas_raw
            if p.get("idPersona") is not None
        ]
        resumen = ResumenListaActual(
            id_version=res.get("idVersion"),
            descripcion=res.get("descripcion"),
            origen=res.get("origen"),
            origen_usuario=res.get("origenUsuario"),
            origen_banco=res.get("origenBanco"),
            total=int(res.get("total") or len(personas)),
            activas=int(res.get("activas") or 0),
            inactivas=int(res.get("inactivas") or 0),
            inexistentes=int(res.get("inexistentes") or 0),
            fecha_carga=res.get("fechaCarga"),
        )
        return ListaActualResponse(banco=banco, resumen=resumen, personas=personas)

    async def listar_usuarios(self, token: str) -> List[UsuarioListaGuardada]:
        raw = await self.client.listar_usuarios(token=token)
        if not raw.get("success", False):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=raw.get("message") or "No se pudieron listar los usuarios de CoopYa.",
            )
        return [
            UsuarioListaGuardada(id=int(u["id"]), usuario=str(u["usuario"]))
            for u in (raw.get("data") or [])
            if u.get("id") is not None
        ]

    async def buscar_listas(
        self,
        token: str,
        usuario_id: Optional[int] = None,
        banco: Optional[str] = None,
        texto: Optional[str] = None,
        pagina: int = 1,
    ) -> BuscarListasResponse:
        raw = await self.client.buscar_listas(
            token=token,
            usuario_id=usuario_id,
            banco=banco,
            texto=texto,
            pagina=pagina,
        )
        if not raw.get("success", False):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=raw.get("message") or "No se pudieron buscar las listas guardadas.",
            )
        listas = [
            ListaGuardadaItem(
                id=int(item["id"]),
                usuario_id=int(item["usuarioId"]),
                usuario=str(item.get("usuario") or ""),
                banco=str(item.get("banco") or ""),
                fecha=item.get("fecha"),
                descripcion=item.get("descripcion"),
                cantidad=int(item.get("cantidad") or 0),
                origen=item.get("origen"),
                es_vigente=bool(item.get("esVigente")),
                es_propia=bool(item.get("esPropia")),
                origen_usuario=item.get("origenUsuario"),
                origen_banco=item.get("origenBanco"),
            )
            for item in (raw.get("data") or [])
        ]
        return BuscarListasResponse(
            listas=listas,
            total=int(raw.get("total") or len(listas)),
            pagina=int(raw.get("pagina") or pagina),
            por_pagina=int(raw.get("porPagina") or 10),
        )

    async def obtener_personas_version(
        self, token: str, id_version: int, enriquecer: bool = True
    ) -> VersionPersonasResponse:
        xlsx_bytes = await self.client.descargar_lista_guardada(
            token=token, id_version=id_version
        )
        try:
            ids, _, _ = extraer_id_personas_de_archivo(
                xlsx_bytes, f"version_{id_version}.xlsx"
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"No se pudo leer el Excel de la versión #{id_version}: {exc}",
            ) from exc
        if enriquecer:
            personas, activas, inactivas = enriquecer_personas_por_ids(ids)
        else:
            personas, activas, inactivas = [], 0, 0
        return VersionPersonasResponse(
            id_version=id_version,
            total=len(ids),
            activas=activas,
            inactivas=inactivas,
            id_personas=ids,
            personas=personas,
        )

    async def agregar_registros(
        self, token: str, req: AgregarRegistrosRequest
    ) -> AgregarRegistrosResponse:
        # 1. Obtener lista base según origen elegido
        descripcion_base: Optional[str] = None
        if req.origen_base == "VERSION":
            assert req.id_version_base is not None
            version_data = await self.obtener_personas_version(
                token=token, id_version=req.id_version_base, enriquecer=False
            )
            base_ids = version_data.id_personas
        else:
            actual = await self.obtener_lista_actual(token=token, banco=req.banco_destino)
            base_ids = [p.id_persona for p in actual.personas]
            descripcion_base = actual.resumen.descripcion

        # 2. Unir deduplicando
        unidos, dup_entrada, ya_en_base, nuevos = _unir_id_personas(
            base_ids, req.id_personas_agregar
        )
        if not unidos:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No hay IdPersona válidos para subir al monolito.",
            )

        # 3. Generar Excel en memoria y subirlo al monolito
        descripcion_final = (
            req.descripcion.strip()
            if req.descripcion is not None and req.descripcion.strip()
            else descripcion_base
        )
        xlsx_bytes = generar_xlsx_id_personas(unidos)
        resp_monolito: Dict[str, Any] = await self.client.importar_archivo(
            token=token,
            banco=req.banco_destino,
            xlsx_bytes=xlsx_bytes,
            descripcion=descripcion_final,
            filename=f"FiltroMasivo_{req.banco_destino}_Unificado.xlsx",
        )

        ok = bool(resp_monolito.get("ok") or resp_monolito.get("success"))
        invalidos_raw = (
            resp_monolito.get("idPersonasInvalidos")
            or resp_monolito.get("invalidos")
            or resp_monolito.get("idsInvalidos")
            or []
        )
        invalidos = [int(x) for x in invalidos_raw if str(x).isdigit()]

        mensaje = str(
            resp_monolito.get("mensaje")
            or resp_monolito.get("message")
            or (
                f"Lista actualizada en {req.banco_destino} con {len(unidos)} personas."
                if ok
                else "El monolito rechazó la importación de la lista."
            )
        )

        return AgregarRegistrosResponse(
            ok=ok,
            mensaje=mensaje,
            banco_destino=req.banco_destino,
            origen_base=req.origen_base,
            id_version_base=req.id_version_base,
            total_base=len(set(base_ids)),
            total_recibidos=len(req.id_personas_agregar),
            duplicados_en_entrada=dup_entrada,
            ya_existentes_en_base=ya_en_base,
            nuevos_agregados=nuevos,
            total_final_subido=len(unidos),
            id_version_nueva=resp_monolito.get("idVersion"),
            activos=resp_monolito.get("activos"),
            inactivos=resp_monolito.get("inactivos"),
            id_personas_invalidos=invalidos,
        )


filtros_masivos_service = FiltrosMasivosService()
