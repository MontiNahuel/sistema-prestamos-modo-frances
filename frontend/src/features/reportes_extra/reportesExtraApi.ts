import { apiClient } from '../../services/api/client';
import type {
  CuentaCorrienteResponse,
  GuardarRendicionesPayload,
  RendicionResumen,
  ResultadoGuardado,
} from './cuentaCorrienteHuarpes';
import type {
  AmsesaBuscarPersonasResponse,
  ModoBusquedaAmsesa,
  ParsearExcelAmsesaResponse,
} from './amsesaPersonas';
import type {
  CatalinasCarteraRequestPayload,
  CatalinasCarteraResponse,
} from './catalinasCartera';
import type {
  CatalinasConciliacionRequestPayload,
  CatalinasConciliacionResponse,
} from './catalinasConciliacion';
import type {
  CatalinasControlMultipleRequestPayload,
  CatalinasControlMultipleResponse,
  RegistrarImputacionesPayload,
  RegistrarImputacionesResponse,
} from './catalinasControlMultiple';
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

/** Ejecuta el reporte 08: control de varios Excel en una sola corrida. */
export async function controlarExcelMultipleCatalinas(
  payload: CatalinasControlMultipleRequestPayload
): Promise<CatalinasControlMultipleResponse> {
  return apiClient<CatalinasControlMultipleResponse>(
    '/api/v1/reportes-extra/catalinas-control-multiple',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}

/** Guarda en el historial lo que sale en el CSV, o lo que se confirma o descarta a mano. */
export async function registrarImputacionesCatalinas(
  payload: RegistrarImputacionesPayload
): Promise<RegistrarImputacionesResponse> {
  return apiClient<RegistrarImputacionesResponse>(
    '/api/v1/reportes-extra/catalinas-control-multiple/imputaciones',
    { method: 'POST', body: JSON.stringify(payload) }
  );
}

/** Deja sin efecto una operación del historial, por ejemplo un CSV que no se cargó. */
export async function anularImputacionesCatalinas(operacion: string): Promise<void> {
  await apiClient(
    `/api/v1/reportes-extra/catalinas-control-multiple/imputaciones/${encodeURIComponent(operacion)}/anular`,
    { method: 'POST' }
  );
}

const RUTA_CUENTA = '/api/v1/reportes-extra/catalinas-cuenta-corriente';

/** Excel de Huarpes guardados. */
export async function listarRendiciones(): Promise<RendicionResumen[]> {
  return apiClient<RendicionResumen[]>(`${RUTA_CUENTA}/rendiciones`);
}

/** Guarda Excel completos; si el mes ya tiene uno, devuelve A_DEFINIR sin guardarlo. */
export async function guardarRendiciones(payload: GuardarRendicionesPayload): Promise<ResultadoGuardado[]> {
  return apiClient<ResultadoGuardado[]>(`${RUTA_CUENTA}/rendiciones`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function quitarRendicion(id: number): Promise<void> {
  await apiClient(`${RUTA_CUENTA}/rendiciones/${id}/quitar`, { method: 'POST' });
}

/** Arma la cuenta de cada persona con los Excel guardados y Oracle. */
export async function calcularCuentaCorriente(): Promise<CuentaCorrienteResponse> {
  return apiClient<CuentaCorrienteResponse>(RUTA_CUENTA);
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

/** Parsea un Excel/CSV para Amsesa exigiendo la columna documento_nro o idsocio. */
export async function parsearExcelAmsesa(
  archivo: File,
  modo: ModoBusquedaAmsesa
): Promise<ParsearExcelAmsesaResponse> {
  const form = new FormData();
  form.append('archivo', archivo);
  return apiClient<ParsearExcelAmsesaResponse>(
    `/api/v1/reportes-extra/amsesa-personas/parsear-excel?modo=${encodeURIComponent(modo)}`,
    {
      method: 'POST',
      body: form,
    }
  );
}

/** Busca personas Amsesa en prestaprod.persona (y cooprod.socio para idsocio). */
export async function buscarPersonasAmsesa(payload: {
  modo: ModoBusquedaAmsesa;
  valores: string[];
}): Promise<AmsesaBuscarPersonasResponse> {
  return apiClient<AmsesaBuscarPersonasResponse>(
    '/api/v1/reportes-extra/amsesa-personas/buscar',
    {
      method: 'POST',
      body: JSON.stringify(payload),
    }
  );
}
