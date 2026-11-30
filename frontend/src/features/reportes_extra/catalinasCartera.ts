import type { TablaReporte } from '../reportes/reportes';

const PERIODO_AAAAMM_RE = /^(19|20)\d{2}(0[1-9]|1[0-2])$/;
const DNI_TOKEN_RE = /^\d{6,10}$/;

function normalizarPeriodoLocal(valor: string): string | null {
  const compacto = valor.trim().replace(/-/g, '');
  if (!compacto || !PERIODO_AAAAMM_RE.test(compacto)) return null;
  return compacto;
}

function normalizarDnisLocal(valor: string): { dnis: string | null; error?: string } {
  const limpio = valor.trim();
  if (!limpio) return { dnis: null };
  const tokens = limpio
    .split(/[\s,;]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  for (const token of tokens) {
    if (!DNI_TOKEN_RE.test(token)) {
      return {
        dnis: null,
        error: `DNI inválido "${token}". Ingrese DNIs numéricos de 6 a 10 dígitos separados por coma.`,
      };
    }
  }
  const normalizado = tokens.join(',');
  if (normalizado.length > 4000) {
    return {
      dnis: null,
      error: 'La lista de DNIs excede el máximo de 4000 caracteres soportado por la consulta.',
    };
  }
  return { dnis: normalizado };
}

export type DiagnosticoCartera =
  | 'AL_DIA'
  | 'ERROR_IMPUTABLE'
  | 'POSIBLE_SOBRANTE'
  | 'MORA_SIN_ERRORES';

export type EstadoCuotaMv = 'SALDADA' | 'PAGO_PARCIAL' | 'IMPAGA';

export interface FiltrosCarteraCatalinasForm {
  dnis: string;
  idprestamo: string;
  periodoDesde: string;
  periodoHasta: string;
  soloConNovedades: boolean;
}

export interface CatalinasCarteraRequestPayload {
  dnis: string | null;
  idprestamo: number | null;
  periodo_desde: string | null;
  periodo_hasta: string | null;
  solo_con_novedades: boolean;
}

export interface CatalinasCarteraPrestamoItem {
  dni: string;
  nombre_persona: string | null;
  idprestamo: number;
  estado_prestamo: string;
  importe_cuota: number;
  plazo: number;
  cuotas_totales: number;
  cuotas_saldadas: number;
  cuotas_parciales: number;
  cuotas_impagas: number;
  saldo_total: number;
  saldo_impago_mv: number;
  total_aplicado: number;
  total_error_68: number;
  total_sin_aplicar: number;
  total_error_menos_uno: number;
  cantidad_errores: number;
  diagnostico: DiagnosticoCartera;
}

export interface CatalinasCarteraCuotaItem {
  dni: string;
  nombre_persona: string | null;
  idprestamo: number;
  estado_prestamo: string;
  idcuota: number;
  plazo: number;
  periodo_haber: string;
  fecha_vto: string | null;
  importe_cuota: number;
  saldo_cuota: number;
  estado_cuota: EstadoCuotaMv;
  cant_cobros_aplicados: number;
  importe_aplicado: number;
  ultimo_idcobro: number | null;
  ultima_fecha_cobro: string | null;
  ultimo_tipo_cobro?: string | null;
  cant_errores: number;
  importe_errores: number;
  detalle_error: string | null;
}

export interface CatalinasCarteraResumen {
  total_prestamos: number;
  prestamos_con_saldo: number;
  prestamos_error_imputable: number;
  prestamos_posible_sobrante: number;
  prestamos_al_dia: number;
  total_cuotas_mostradas: number;
  saldo_total_cartera: number;
  total_cuotas_plazo: number;
  total_cuotas_saldadas: number;
  total_cuotas_parciales: number;
  total_cuotas_impagas: number;
  saldo_impago_mv_total: number;
  total_aplicado_cobros: number;
  errores_imputables_monto: number;
  posible_sobrante_monto: number;
}

export interface CatalinasCarteraResponse {
  mv_ultima_actualizacion: string | null;
  parametros: CatalinasCarteraRequestPayload;
  resumen: CatalinasCarteraResumen;
  prestamos: CatalinasCarteraPrestamoItem[];
  cuotas: CatalinasCarteraCuotaItem[];
}

export const FILTROS_CARTERA_INICIALES: FiltrosCarteraCatalinasForm = {
  dnis: '',
  idprestamo: '',
  periodoDesde: '',
  periodoHasta: '',
  soloConNovedades: true,
};

export function construirPayloadCartera(
  filtros: FiltrosCarteraCatalinasForm
): { payload?: CatalinasCarteraRequestPayload; error?: string } {
  const { dnis, error: errorDnis } = normalizarDnisLocal(filtros.dnis);
  if (errorDnis) return { error: errorDnis };

  let idprestamo: number | null = null;
  if (filtros.idprestamo.trim()) {
    const parsed = Number(filtros.idprestamo.trim());
    if (!Number.isInteger(parsed) || parsed <= 0) {
      return { error: 'El ID de préstamo debe ser un número entero positivo.' };
    }
    idprestamo = parsed;
  }

  let periodoDesde: string | null = null;
  if (filtros.periodoDesde.trim()) {
    periodoDesde = normalizarPeriodoLocal(filtros.periodoDesde);
    if (!periodoDesde) return { error: 'Período desde inválido (formato AAAA-MM).' };
  }

  let periodoHasta: string | null = null;
  if (filtros.periodoHasta.trim()) {
    periodoHasta = normalizarPeriodoLocal(filtros.periodoHasta);
    if (!periodoHasta) return { error: 'Período hasta inválido (formato AAAA-MM).' };
  }

  if (periodoDesde && periodoHasta && periodoHasta < periodoDesde) {
    return { error: 'El período hasta no puede ser anterior al período desde.' };
  }

  return {
    payload: {
      dnis,
      idprestamo,
      periodo_desde: periodoDesde,
      periodo_hasta: periodoHasta,
      solo_con_novedades: filtros.soloConNovedades,
    },
  };
}

export function etiquetaDiagnosticoCartera(diag: DiagnosticoCartera): string {
  switch (diag) {
    case 'ERROR_IMPUTABLE':
      return 'Error imputable a deuda';
    case 'POSIBLE_SOBRANTE':
      return 'Posible sobrante (saldado)';
    case 'MORA_SIN_ERRORES':
      return 'Mora sin errores pendientes';
    case 'AL_DIA':
      return 'Al día / Saldado';
  }
}

export function claseBadgeDiagnosticoCartera(diag: DiagnosticoCartera): string {
  switch (diag) {
    case 'AL_DIA':
      return 'reportes-estado reportes-estado-pagada';
    case 'ERROR_IMPUTABLE':
      return 'reportes-estado reportes-estado-pendiente';
    case 'POSIBLE_SOBRANTE':
    case 'MORA_SIN_ERRORES':
      return 'reportes-estado reportes-estado-vencida';
  }
}

export function etiquetaEstadoCuotaMv(estado: EstadoCuotaMv): string {
  if (estado === 'SALDADA') return 'Saldada';
  if (estado === 'PAGO_PARCIAL') return 'Pago parcial';
  return 'Impaga';
}

export function claseBadgeEstadoCuotaMv(estado: EstadoCuotaMv): string {
  if (estado === 'SALDADA') return 'reportes-estado reportes-estado-pagada';
  if (estado === 'PAGO_PARCIAL') return 'reportes-estado reportes-estado-pendiente';
  return 'reportes-estado reportes-estado-vencida';
}

export function construirTablaExcelCarteraPrestamos(
  prestamos: CatalinasCarteraPrestamoItem[]
): TablaReporte {
  return {
    titulo: 'Cartera Catalinas por Préstamo',
    columnas: [
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre_persona', titulo: 'Persona' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      { key: 'estado_prestamo', titulo: 'Estado Préstamo' },
      { key: 'diagnostico', titulo: 'Diagnóstico' },
      { key: 'importe_cuota', titulo: 'Valor Cuota', tipo: 'dinero' },
      { key: 'cuotas_saldadas', titulo: 'Saldadas', tipo: 'numero' },
      { key: 'cuotas_parciales', titulo: 'Parciales', tipo: 'numero' },
      { key: 'cuotas_impagas', titulo: 'Impagas', tipo: 'numero' },
      { key: 'saldo_impago_mv', titulo: 'Saldo Impago MV', tipo: 'dinero' },
      { key: 'total_aplicado', titulo: 'Total Aplicado', tipo: 'dinero' },
      { key: 'total_error_68', titulo: 'Error 68', tipo: 'dinero' },
      { key: 'total_sin_aplicar', titulo: 'Sin Aplicar', tipo: 'dinero' },
      { key: 'total_error_menos_uno', titulo: 'Error -1', tipo: 'dinero' },
    ],
    filas: prestamos.map((item) => ({
      dni: item.dni,
      nombre_persona: item.nombre_persona,
      idprestamo: item.idprestamo,
      estado_prestamo: item.estado_prestamo,
      diagnostico: etiquetaDiagnosticoCartera(item.diagnostico),
      importe_cuota: Math.round(item.importe_cuota * 100),
      cuotas_saldadas: item.cuotas_saldadas,
      cuotas_parciales: item.cuotas_parciales,
      cuotas_impagas: item.cuotas_impagas,
      saldo_impago_mv: Math.round(item.saldo_impago_mv * 100),
      total_aplicado: Math.round(item.total_aplicado * 100),
      total_error_68: Math.round(item.total_error_68 * 100),
      total_sin_aplicar: Math.round(item.total_sin_aplicar * 100),
      total_error_menos_uno: Math.round(item.total_error_menos_uno * 100),
    })),
  };
}

export function construirTablaExcelCarteraCuotas(
  cuotas: CatalinasCarteraCuotaItem[]
): TablaReporte {
  return {
    titulo: 'Detalle Cuotas Catalinas',
    columnas: [
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre_persona', titulo: 'Persona' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      { key: 'idcuota', titulo: 'N° Cuota', tipo: 'numero' },
      { key: 'periodo_haber', titulo: 'Período Haber' },
      { key: 'fecha_vto', titulo: 'Vencimiento', tipo: 'fecha' },
      { key: 'estado_cuota', titulo: 'Estado Cuota' },
      { key: 'importe_cuota', titulo: 'Importe Cuota', tipo: 'dinero' },
      { key: 'saldo_cuota', titulo: 'Saldo Impago', tipo: 'dinero' },
      { key: 'importe_aplicado', titulo: 'Aplicado Cobros', tipo: 'dinero' },
      { key: 'ultimo_idcobro', titulo: 'Último ID Cobro', tipo: 'numero' },
      { key: 'ultima_fecha_cobro', titulo: 'Última Fecha Cobro', tipo: 'fecha' },
      { key: 'importe_errores', titulo: 'Importe Errores', tipo: 'dinero' },
      { key: 'detalle_error', titulo: 'Detalle Error' },
    ],
    filas: cuotas.map((c) => ({
      dni: c.dni,
      nombre_persona: c.nombre_persona,
      idprestamo: c.idprestamo,
      idcuota: c.idcuota,
      periodo_haber: c.periodo_haber,
      fecha_vto: c.fecha_vto,
      estado_cuota: etiquetaEstadoCuotaMv(c.estado_cuota),
      importe_cuota: Math.round(c.importe_cuota * 100),
      saldo_cuota: Math.round(c.saldo_cuota * 100),
      importe_aplicado: Math.round(c.importe_aplicado * 100),
      ultimo_idcobro: c.ultimo_idcobro,
      ultima_fecha_cobro: c.ultima_fecha_cobro,
      importe_errores: Math.round(c.importe_errores * 100),
      detalle_error: c.detalle_error,
    })),
  };
}
