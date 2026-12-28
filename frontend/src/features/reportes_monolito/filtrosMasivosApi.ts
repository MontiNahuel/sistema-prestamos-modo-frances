import { apiClient, apiFetchRaw } from '../../services/api/client';

export type BancoFiltroMasivo = 'ICBC' | 'BAPRO' | 'BNA' | 'COMERCIO';
export type OrigenBaseLista = 'ACTUAL' | 'VERSION';
export type FuenteBusquedaAltas = 'COOPYA_PERSONA' | 'ORACLE_PRESTAMO';
export type CampoFechaOracle = 'VENCIMIENTO_CUOTA' | 'FECHA_ALTA';

export const BANCOS_FILTRO_MASIVO: { value: BancoFiltroMasivo; label: string }[] = [
  { value: 'BAPRO', label: 'BAPRO' },
  { value: 'ICBC', label: 'ICBC' },
  { value: 'BNA', label: 'Banco Nación (BNA)' },
  { value: 'COMERCIO', label: 'COMERCIO' },
];

export interface PersonaListaItem {
  id_persona: number;
  fecha: string | null;
  apellido: string | null;
  nombre: string | null;
  numero_doc: string | null;
  estado: string;
}

export interface ResumenListaActual {
  id_version: number | null;
  descripcion: string | null;
  origen: string | null;
  origen_usuario: string | null;
  origen_banco: string | null;
  total: number;
  activas: number;
  inactivas: number;
  inexistentes: number;
  fecha_carga: string | null;
}

export interface ListaActualResponse {
  banco: BancoFiltroMasivo;
  resumen: ResumenListaActual;
  personas: PersonaListaItem[];
}

export interface UsuarioListaGuardada {
  id: number;
  usuario: string;
}

export interface ListaGuardadaItem {
  id: number;
  usuario_id: number;
  usuario: string;
  banco: string;
  fecha: string | null;
  descripcion: string | null;
  cantidad: number;
  origen: string | null;
  es_vigente: boolean;
  es_propia: boolean;
  origen_usuario: string | null;
  origen_banco: string | null;
}

export interface BuscarListasResponse {
  listas: ListaGuardadaItem[];
  total: number;
  pagina: number;
  por_pagina: number;
}

export interface VersionPersonasResponse {
  id_version: number;
  total: number;
  activas: number;
  inactivas: number;
  id_personas: number[];
  personas: PersonaListaItem[];
}

export interface ParsearExcelResponse {
  archivo: string;
  total_filas_validas: number;
  id_personas_unicos: number[];
  duplicados_en_archivo: number;
  filas_invalidas: string[];
}

export interface AgregarRegistrosPayload {
  banco_destino: BancoFiltroMasivo;
  origen_base: OrigenBaseLista;
  id_version_base?: number | null;
  id_personas_agregar: number[];
  descripcion?: string | null;
}

export interface AgregarRegistrosResponse {
  ok: boolean;
  mensaje: string;
  banco_destino: BancoFiltroMasivo;
  origen_base: OrigenBaseLista;
  id_version_base: number | null;
  total_base: number;
  total_recibidos: number;
  duplicados_en_entrada: number;
  ya_existentes_en_base: number;
  nuevos_agregados: number;
  total_final_subido: number;
  id_version_nueva: number | null;
  activos: number | null;
  inactivos: number | null;
  id_personas_invalidos: number[];
}

export interface TipoOrganismoItem {
  id: number;
  nombre: string;
  activo: boolean;
}

export interface PersonaFechaAltaItem {
  id_persona: number;
  apellido: string | null;
  nombre: string | null;
  numero_doc: string | null;
  estado: string;
  fecha_alta: string | null;
  tipo_id: number | null;
  tipo_nombre: string | null;
}

export interface BuscarPorFechaAltaResponse {
  fecha_desde: string;
  fecha_hasta: string;
  tipo_ids: number[];
  fuente: FuenteBusquedaAltas;
  campo_fecha_oracle: CampoFechaOracle;
  numero_cuota: number | null;
  total: number;
  activas: number;
  inactivas: number;
  id_personas: number[];
  muestra: PersonaFechaAltaItem[];
  no_sincronizadas: number;
  id_personas_no_sincronizadas: number[];
  muestra_no_sincronizadas: PersonaFechaAltaItem[];
}

const BASE = '/api/v1/reportes/monolito/filtros-masivos';

export function obtenerListaActual(banco: BancoFiltroMasivo): Promise<ListaActualResponse> {
  return apiClient<ListaActualResponse>(`${BASE}/actual?banco=${encodeURIComponent(banco)}`);
}

export function listarUsuariosListas(): Promise<UsuarioListaGuardada[]> {
  return apiClient<UsuarioListaGuardada[]>(`${BASE}/usuarios`);
}

export function buscarListasGuardadas(params: {
  usuario_id?: number | null;
  banco?: BancoFiltroMasivo | '' | null;
  texto?: string;
  pagina?: number;
}): Promise<BuscarListasResponse> {
  const qs = new URLSearchParams();
  if (params.usuario_id) qs.set('usuario_id', String(params.usuario_id));
  if (params.banco) qs.set('banco', params.banco);
  if (params.texto && params.texto.trim()) qs.set('texto', params.texto.trim());
  qs.set('pagina', String(params.pagina ?? 1));
  return apiClient<BuscarListasResponse>(`${BASE}/listas?${qs.toString()}`);
}

export function obtenerPersonasVersion(idVersion: number): Promise<VersionPersonasResponse> {
  return apiClient<VersionPersonasResponse>(`${BASE}/listas/${idVersion}/personas`);
}

export function parsearExcelIdPersonas(archivo: File): Promise<ParsearExcelResponse> {
  const form = new FormData();
  form.append('archivo', archivo);
  return apiClient<ParsearExcelResponse>(`${BASE}/parsear-excel`, {
    method: 'POST',
    body: form,
  });
}

export function agregarRegistrosLista(
  payload: AgregarRegistrosPayload
): Promise<AgregarRegistrosResponse> {
  return apiClient<AgregarRegistrosResponse>(`${BASE}/agregar`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

async function dispararDescargaBlob(
  endpoint: string,
  nombreArchivo: string,
  options?: RequestInit
): Promise<void> {
  const resp = await apiFetchRaw(endpoint, options);
  const blob = await resp.blob();
  const url = URL.createObjectURL(blob);
  try {
    const link = document.createElement('a');
    link.href = url;
    link.download = nombreArchivo;
    document.body.appendChild(link);
    link.click();
    link.remove();
  } finally {
    URL.revokeObjectURL(url);
  }
}

export function descargarListaActual(banco: BancoFiltroMasivo): Promise<void> {
  return dispararDescargaBlob(
    `${BASE}/descargar-actual?banco=${encodeURIComponent(banco)}`,
    `FiltroMasivo_${banco}_Vigente.xlsx`
  );
}

export function descargarListaVersion(idVersion: number, etiqueta: string): Promise<void> {
  return dispararDescargaBlob(
    `${BASE}/descargar-version/${idVersion}`,
    `Lista_${etiqueta}_${idVersion}.xlsx`
  );
}

export function listarTiposOrganismo(signal?: AbortSignal): Promise<TipoOrganismoItem[]> {
  return apiClient<TipoOrganismoItem[]>(`${BASE}/tipos-organismo`, { signal });
}

export function buscarPersonasPorFechaAlta(payload: {
  fecha_desde: string;
  fecha_hasta: string;
  tipo_ids: number[];
  fuente?: FuenteBusquedaAltas;
  campo_fecha_oracle?: CampoFechaOracle;
  numero_cuota?: number | null;
  solo_cuotas_activas?: boolean;
}): Promise<BuscarPorFechaAltaResponse> {
  return apiClient<BuscarPorFechaAltaResponse>(`${BASE}/buscar-por-fecha-alta`, {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export function descargarExcelAltasFaltantes(idPersonas: number[]): Promise<void> {
  const hoy = new Date().toISOString().slice(0, 10);
  return dispararDescargaBlob(
    `${BASE}/exportar-excel-altas`,
    `Altas_Faltantes_CoopYa_${hoy}.xlsx`,
    {
      method: 'POST',
      body: JSON.stringify({ id_personas: idPersonas }),
    }
  );
}
