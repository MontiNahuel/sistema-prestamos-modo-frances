from typing import Any, Dict, Optional
import httpx
from fastapi import HTTPException, status
from app.core.config import settings


class MonolitoFiltrosMasivosClient:
    """Cliente HTTP asíncrono contra los endpoints /Procesos/* del monolito CoopYa."""

    def __init__(self, base_url: Optional[str] = None, timeout: float = 45.0):
        self.base_url = (base_url or settings.COOPYA_BASE_URL).rstrip("/")
        self.timeout = timeout

    def _verificar_respuesta_http(self, resp: httpx.Response, operacion: str) -> None:
        if resp.status_code in (301, 302, 303, 307, 308):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="La sesión en CoopYa expiró o no tiene permiso para Filtros Masivos.",
            )
        if resp.status_code == 401 or resp.status_code == 403:
            raise HTTPException(
                status_code=resp.status_code,
                detail="Sin autorización en CoopYa para operar sobre Filtros Masivos.",
            )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"CoopYa respondió HTTP {resp.status_code} al {operacion}.",
            )

    async def _post_json(
        self, ruta: str, payload: Dict[str, Any], operacion: str
    ) -> Dict[str, Any]:
        url = f"{self.base_url}{ruta}"
        try:
            async with httpx.AsyncClient(
                verify=False, timeout=self.timeout, follow_redirects=False
            ) as client:
                resp = await client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"No se pudo comunicar con CoopYa al {operacion}: {exc}",
            ) from exc

        self._verificar_respuesta_http(resp, operacion)
        try:
            data = resp.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"CoopYa devolvió una respuesta no-JSON al {operacion}.",
            ) from exc
        if not isinstance(data, dict):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Formato inesperado de CoopYa al {operacion}.",
            )
        return data

    async def _post_blob(
        self, ruta: str, payload: Dict[str, Any], operacion: str
    ) -> bytes:
        url = f"{self.base_url}{ruta}"
        try:
            async with httpx.AsyncClient(
                verify=False, timeout=self.timeout, follow_redirects=False
            ) as client:
                resp = await client.post(url, json=payload)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"No se pudo comunicar con CoopYa al {operacion}: {exc}",
            ) from exc

        self._verificar_respuesta_http(resp, operacion)
        content_type = (resp.headers.get("content-type") or "").lower()
        if "application/json" in content_type or "text/html" in content_type:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"CoopYa no devolvió un archivo Excel al {operacion}.",
            )
        return resp.content

    async def obtener_lista_actual(self, token: str, banco: str) -> Dict[str, Any]:
        return await self._post_json(
            "/Procesos/ObtenerPresentacionFiltroMasivo",
            {"token": token, "banco": banco},
            f"consultar la lista vigente de {banco}",
        )

    async def listar_usuarios(self, token: str) -> Dict[str, Any]:
        return await self._post_json(
            "/Procesos/UsuariosListasGuardadas",
            {"token": token},
            "listar usuarios con listas guardadas",
        )

    async def buscar_listas(
        self,
        token: str,
        usuario_id: Optional[int] = None,
        banco: Optional[str] = None,
        texto: Optional[str] = None,
        pagina: int = 1,
    ) -> Dict[str, Any]:
        return await self._post_json(
            "/Procesos/BuscarListasGuardadas",
            {
                "token": token,
                "usuarioId": usuario_id,
                "banco": banco or None,
                "texto": (texto or "").strip() or None,
                "pagina": pagina,
            },
            "buscar listas guardadas",
        )

    async def descargar_lista_guardada(self, token: str, id_version: int) -> bytes:
        return await self._post_blob(
            "/Procesos/DescargarListaGuardada",
            {"token": token, "idVersion": id_version},
            f"descargar la lista guardada #{id_version}",
        )

    async def descargar_lista_actual(self, token: str, banco: str) -> bytes:
        return await self._post_blob(
            "/Procesos/DescargarPresentacionFiltroMasivo",
            {"token": token, "banco": banco},
            f"descargar la lista vigente de {banco}",
        )

    async def importar_archivo(
        self,
        token: str,
        banco: str,
        xlsx_bytes: bytes,
        descripcion: Optional[str] = None,
        filename: str = "filtro_masivo_unificado.xlsx",
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/Procesos/ImportarPresentacionFiltroMasivoArchivo"
        data = {
            "token": token,
            "banco": banco,
            "descripcion": (descripcion or "").strip(),
        }
        files = {
            "archivoExcel": (
                filename,
                xlsx_bytes,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        }
        try:
            async with httpx.AsyncClient(
                verify=False, timeout=max(self.timeout, 60.0), follow_redirects=False
            ) as client:
                resp = await client.post(url, data=data, files=files)
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"No se pudo subir la lista a CoopYa: {exc}",
            ) from exc

        self._verificar_respuesta_http(resp, f"importar la lista de {banco}")
        try:
            parsed = resp.json()
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="CoopYa devolvió una respuesta inválida al importar la lista.",
            ) from exc
        if not isinstance(parsed, dict):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Formato inesperado al importar la lista en CoopYa.",
            )
        return parsed


monolito_filtros_client = MonolitoFiltrosMasivosClient()
