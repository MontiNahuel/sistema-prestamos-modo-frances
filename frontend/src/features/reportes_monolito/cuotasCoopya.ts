export type EstadoCuota = 'COBRADO' | 'PARCIAL' | 'RECHAZADO' | 'REVERTIDO' | 'ESPERANDO' | 'SIN_PRESENTAR' | 'INACTIVA';

export interface Opcion {
  id: string;
  titulo: string;
  /** Figura en la lista pero todavía no se puede elegir. */
  proximamente?: boolean;
}

export const SERVICIOS: Opcion[] = [
  { id: 'CUOTA_SOCIAL', titulo: 'Cuota Social' },
  { id: 'ASISTODO', titulo: 'Asistodo', proximamente: true },
  { id: 'SERVICIO_ESPECIAL', titulo: 'Servicio especial', proximamente: true },
];

export const BANCOS: Opcion[] = [
  { id: 'ICBC', titulo: 'ICBC' },
  { id: 'BAPRO', titulo: 'Banco Provincia', proximamente: true },
  { id: 'NACION', titulo: 'Banco Nación', proximamente: true },
];

export const ESTADOS: (Opcion & { id: EstadoCuota; clase: string })[] = [
  { id: 'COBRADO', titulo: 'Cobrado', clase: 'bg-green-100 text-green-800' },
  { id: 'PARCIAL', titulo: 'Cobrado parcial', clase: 'bg-lime-100 text-lime-800' },
  { id: 'RECHAZADO', titulo: 'Rechazado', clase: 'bg-red-100 text-red-800' },
  { id: 'REVERTIDO', titulo: 'Revertido', clase: 'bg-orange-100 text-orange-800' },
  { id: 'ESPERANDO', titulo: 'Esperando respuesta', clase: 'bg-amber-100 text-amber-800' },
  { id: 'SIN_PRESENTAR', titulo: 'Sin presentar', clase: 'bg-slate-100 text-slate-700' },
  { id: 'INACTIVA', titulo: 'Inactiva', clase: 'bg-slate-100 text-slate-500' },
];

export interface FiltrosCuotas {
  servicios: string[];
  bancos: string[];
  estados: string[];
  haber_desde: string;
  haber_hasta: string;
  buscar: string;
}

export interface FilaCuota {
  id_persona: number;
  apellido: string;
  nombre: string;
  documento: string;
  haber: string;
  estado: EstadoCuota;
  importe_centavos: number;
  cobrado_centavos: number;
  cbu: string;
  lista: number | null;
  vencimiento: string | null;
  motivo: string;
  envios: number;
  sin_responder: number;
}

export interface PaginaCuotas {
  filas: FilaCuota[];
  total: number;
  pagina: number;
  paginas: number;
  totales: { estado: EstadoCuota; cuotas: number; importe_centavos: number; cobrado_centavos: number }[];
}

/** El haber que se cobra en un mes es, por lo general, el del mes anterior. */
export function haberAnterior(hoy: string): string {
  const [anio, mes] = hoy.split('-').map(Number);
  return mes === 1 ? `${anio - 1}-12` : `${anio}-${String(mes - 1).padStart(2, '0')}`;
}

export function filtrosIniciales(hoy: string): FiltrosCuotas {
  const haber = haberAnterior(hoy);
  return {
    servicios: ['CUOTA_SOCIAL'],
    bancos: ['ICBC'],
    estados: ['COBRADO', 'PARCIAL', 'RECHAZADO', 'REVERTIDO', 'ESPERANDO'],
    haber_desde: haber,
    haber_hasta: haber,
    buscar: '',
  };
}

/** Explica qué falta elegir, o devuelve vacío si se puede consultar. */
export function validarFiltros(filtros: FiltrosCuotas): string {
  if (!filtros.servicios.length) return 'Elegí al menos un servicio.';
  if (!filtros.bancos.length) return 'Elegí al menos un banco.';
  if (!filtros.estados.length) return 'Elegí al menos un estado.';
  if (!filtros.haber_desde || !filtros.haber_hasta) return 'Elegí el haber desde y hasta.';
  if (filtros.haber_desde > filtros.haber_hasta) return 'El haber desde debe ser anterior o igual al haber hasta.';
  return '';
}

export function resumenSeleccion(opciones: Opcion[], elegidas: string[]): string {
  const titulos = opciones.filter(o => elegidas.includes(o.id)).map(o => o.titulo);
  if (!titulos.length) return 'Ninguno';
  return titulos.length <= 2 ? titulos.join(', ') : `${titulos.length} elegidos`;
}

export function nombreExcel(filtros: FiltrosCuotas): string {
  const { haber_desde: desde, haber_hasta: hasta } = filtros;
  return `cuota_social_haber_${desde === hasta ? desde : `${desde}_a_${hasta}`}.xlsx`;
}
