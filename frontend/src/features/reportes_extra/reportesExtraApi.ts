import { apiClient } from '../../services/api/client';
import type {
  CatalinasCarteraRequestPayload,
  CatalinasCarteraResponse,
} from './catalinasCartera';
import type {
  CatalinasConciliacionRequestPayload,
  CatalinasConciliacionResponse,
} from './catalinasConciliacion';
import type {
  CatalinasControlSimpleRequestPayload,
  CatalinasControlSimpleResponse,
} from './catalinasControlSimple';
import type {
  CatalinasLoteDetalleResponse,
  CatalinasLotesRequestPayload,
  CatalinasLotesResponse,
} from './catalinasLotes';
import type {
  ReporteExtraCatalinasRequestPayload,
  ReporteExtraCatalinasResponse,
} from './reportesExtra';

/** Ejecuta la consulta parametrizada de cobros Canal 12 / Prestador 68 contra Oracle. */
export async function consultarCatalinasCobros(
  payload: ReporteExtraCatalinasRequestPayload
): Promise<ReporteExtraCatalinasResponse> {
  return apiClient<ReporteExtraCatalinasResponse>('/api/v1/reportes-extra/catalinas-cobros', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** Ejecuta el reporte 02: estado de cartera y cuotas (MV_PRESTAMOS_MORA_COMPLETA + cobros). */
export async function consultarCatalinasCartera(
  payload: CatalinasCarteraRequestPayload
): Promise<CatalinasCarteraResponse> {
  return apiClient<CatalinasCarteraResponse>('/api/v1/reportes-extra/catalinas-cartera', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** Ejecuta el reporte 03: conciliación y simulador de imputación virtual sobre filas Excel. */
export async function simularConciliacionCatalinas(
  payload: CatalinasConciliacionRequestPayload
): Promise<CatalinasConciliacionResponse> {
  return apiClient<CatalinasConciliacionResponse>('/api/v1/reportes-extra/catalinas-conciliacion', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** Ejecuta el reporte 04: control simple binario (Cobrado / No cobrado + error de cobrodetalle). */
export async function controlarExcelSimpleCatalinas(
  payload: CatalinasControlSimpleRequestPayload
): Promise<CatalinasControlSimpleResponse> {
  return apiClient<CatalinasControlSimpleResponse>(
    '/api/v1/reportes-extra/catalinas-control-simple',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

/** Ejecuta el reporte 05: listado y auditoría de lotes (IDCOBRO) Huarpes Canal 12. */
export async function listarLotesHuarpesCatalinas(
  payload: CatalinasLotesRequestPayload
): Promise<CatalinasLotesResponse> {
  return apiClient<CatalinasLotesResponse>('/api/v1/reportes-extra/catalinas-lotes', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

/** Obtiene el detalle interno de registros Catalinas (Prestador 68) dentro de un IDCOBRO. */
export async function obtenerDetalleLoteHuarpes(
  idcobro: number
): Promise<CatalinasLoteDetalleResponse> {
  return apiClient<CatalinasLoteDetalleResponse>(
    `/api/v1/reportes-extra/catalinas-lotes/${idcobro}/detalle`,
    {
      method: 'GET',
    }
  );
}
