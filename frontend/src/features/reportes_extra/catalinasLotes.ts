import type { TablaReporte } from '../reportes/reportes';

export type ClasificacionLote = 'MASIVO' | 'SECUNDARIO' | 'CANCELACION' | 'MANUAL';
export type EstadoDetalleLote = 'APLICADO' | 'ERROR' | 'SIN_APLICAR';

export interface FiltrosLotesHuarpesForm {
  periodoDesde: string;
  periodoHasta: string;
  incluirCancelaciones: boolean;
}

export interface CatalinasLotesRequestPayload {
  periodo_desde: string;
  periodo_hasta: string | null;
  incluir_cancelaciones: boolean;
}

export interface CatalinasLoteAuditoriaItem {
  idcobro: number;
  periodo_haber: string | null;
  fecha_recepcion: string | null;
  idtipocobro: number;
  tipo_cobro: string;
  clasificacion: ClasificacionLote;
  cant_registros_lote: number;
  filas_aplicadas_68: number;
  importe_aplicado_68: number;
  filas_error_68: number;
  importe_error_68: number;
  filas_sin_aplicar_68: number;
  importe_sin_aplicar_68: number;
  cuota_min_periodo: string | null;
  cuota_max_periodo: string | null;
  alertas: string[];
}

export interface CatalinasLotesResumen {
  total_lotes: number;
  lotes_masivos: number;
  lotes_secundarios: number;
  lotes_cancelacion: number;
  lotes_manuales: number;
  lotes_con_alertas: number;
  meses_sin_lote_count: number;
  importe_aplicado_total: number;
  importe_errores_68_total: number;
}

export interface CatalinasLotesResponse {
  parametros: CatalinasLotesRequestPayload;
  meses_sin_lote: string[];
  resumen: CatalinasLotesResumen;
  lotes: CatalinasLoteAuditoriaItem[];
}

export interface CatalinasLoteDetalleItem {
  idcobroreg: number;
  dni: string;
  nombre_persona: string | null;
  idprestamo: number | null;
  periodo_cuota: string | null;
  importe: number;
  estado: EstadoDetalleLote;
  detalle_error: string | null;
}

export interface CatalinasLoteDetalleResponse {
  idcobro: number;
  periodo_haber: string | null;
  fecha_recepcion: string | null;
  tipo_cobro: string;
  total_filas: number;
  importe_aplicado: number;
  importe_error: number;
  importe_sin_aplicar: number;
  filas: CatalinasLoteDetalleItem[];
}

export const FILTROS_LOTES_INICIALES: FiltrosLotesHuarpesForm = {
  periodoDesde: '2025-01',
  periodoHasta: '',
  incluirCancelaciones: true,
};

const PERIODO_RE = /^(19|20)\d{2}(0[1-9]|1[0-2])$/;

export function construirPayloadLotes(
  filtros: FiltrosLotesHuarpesForm
): { payload?: CatalinasLotesRequestPayload; error?: string } {
  const desde = filtros.periodoDesde.trim().replace(/-/g, '');
  if (!PERIODO_RE.test(desde)) {
    return { error: 'Debe indicar un período desde válido (AAAA-MM).' };
  }

  let hasta: string | null = null;
  if (filtros.periodoHasta.trim()) {
    const limpio = filtros.periodoHasta.trim().replace(/-/g, '');
    if (!PERIODO_RE.test(limpio)) {
      return { error: 'El período hasta debe tener formato válido (AAAA-MM).' };
    }
    if (limpio < desde) {
      return { error: 'El período hasta no puede ser anterior al período desde.' };
    }
    hasta = limpio;
  }

  return {
    payload: {
      periodo_desde: desde,
      periodo_hasta: hasta,
      incluir_cancelaciones: filtros.incluirCancelaciones,
    },
  };
}

export function etiquetaClasificacionLote(clasif: ClasificacionLote): string {
  switch (clasif) {
    case 'MASIVO':
      return 'Masivo Huarpes';
    case 'SECUNDARIO':
      return 'Secundario / Reimputación';
    case 'CANCELACION':
      return 'Cancelación anticipada';
    case 'MANUAL':
      return 'Cobro manual';
  }
}

export function claseBadgeClasificacionLote(clasif: ClasificacionLote): string {
  if (clasif === 'MASIVO') return 'reportes-estado reportes-estado-pagada';
  if (clasif === 'SECUNDARIO' || clasif === 'MANUAL') return 'reportes-estado reportes-estado-pendiente';
  return 'reportes-estado reportes-estado-vencida';
}

export function claseBadgeEstadoDetalleLote(estado: EstadoDetalleLote): string {
  if (estado === 'APLICADO') return 'reportes-estado reportes-estado-pagada';
  if (estado === 'SIN_APLICAR') return 'reportes-estado reportes-estado-pendiente';
  return 'reportes-estado reportes-estado-vencida';
}

export function construirTablaExcelLotes(lotes: CatalinasLoteAuditoriaItem[]): TablaReporte {
  return {
    titulo: 'Auditoría Lotes Huarpes',
    columnas: [
      { key: 'idcobro', titulo: 'ID Lote', tipo: 'numero' },
      { key: 'periodo_haber', titulo: 'Período Haber' },
      { key: 'fecha_recepcion', titulo: 'Fecha Recepción', tipo: 'fecha' },
      { key: 'clasificacion', titulo: 'Clasificación' },
      { key: 'tipo_cobro', titulo: 'Tipo Cobro' },
      { key: 'cant_registros_lote', titulo: 'Registros Lote', tipo: 'numero' },
      { key: 'filas_aplicadas_68', titulo: 'Aplicadas 68', tipo: 'numero' },
      { key: 'importe_aplicado_68', titulo: 'Importe Aplicado 68', tipo: 'dinero' },
      { key: 'filas_error_68', titulo: 'Errores 68', tipo: 'numero' },
      { key: 'importe_error_68', titulo: 'Importe Errores 68', tipo: 'dinero' },
      { key: 'cuotas_rango', titulo: 'Cuotas Tocadas' },
      { key: 'alertas', titulo: 'Alertas' },
    ],
    filas: lotes.map((l) => ({
      idcobro: l.idcobro,
      periodo_haber: l.periodo_haber ?? 'Sin período',
      fecha_recepcion: l.fecha_recepcion,
      clasificacion: etiquetaClasificacionLote(l.clasificacion),
      tipo_cobro: l.tipo_cobro,
      cant_registros_lote: l.cant_registros_lote,
      filas_aplicadas_68: l.filas_aplicadas_68,
      importe_aplicado_68: Math.round(l.importe_aplicado_68 * 100),
      filas_error_68: l.filas_error_68,
      importe_error_68: Math.round(l.importe_error_68 * 100),
      cuotas_rango:
        l.cuota_min_periodo && l.cuota_max_periodo
          ? `${l.cuota_min_periodo} → ${l.cuota_max_periodo}`
          : '-',
      alertas: l.alertas.join(' · ') || '-',
    })),
  };
}

export function construirTablaExcelDetalleLote(
  detalle: CatalinasLoteDetalleResponse
): TablaReporte {
  return {
    titulo: `Detalle Lote #${detalle.idcobro}`,
    columnas: [
      { key: 'idcobroreg', titulo: 'Reg', tipo: 'numero' },
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre_persona', titulo: 'Persona' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      { key: 'periodo_cuota', titulo: 'Período Cuota' },
      { key: 'importe', titulo: 'Importe', tipo: 'dinero' },
      { key: 'estado', titulo: 'Estado' },
      { key: 'detalle_error', titulo: 'Error / Detalle' },
    ],
    filas: detalle.filas.map((f) => ({
      idcobroreg: f.idcobroreg,
      dni: f.dni,
      nombre_persona: f.nombre_persona,
      idprestamo: f.idprestamo,
      periodo_cuota: f.periodo_cuota,
      importe: Math.round(f.importe * 100),
      estado: f.estado,
      detalle_error: f.detalle_error ?? (f.estado === 'APLICADO' ? 'APLICADO' : '-'),
    })),
  };
}
