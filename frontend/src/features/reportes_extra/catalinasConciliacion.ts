import type { TablaReporte } from '../reportes/reportes';

export type CategoriaConciliacion =
  | 'IMPUTADO_ORACLE'
  | 'FALTA_IMPUTAR'
  | 'SOBRANTE_SALDADO'
  | 'SOBRANTE_SIMULACION'
  | 'SIN_PRESTAMO';

export interface CatalinasExcelFilaInput {
  archivo: string;
  fila_excel: number;
  dni: string;
  nombre: string | null;
  importe: number;
  fecha: string;
  prestador: string | null;
}

export interface CatalinasConciliacionRequestPayload {
  filas: CatalinasExcelFilaInput[];
  tolerancia_pct: number;
  margen_dias_lote: number;
}

export interface CatalinasLoteDetectado {
  fecha_excel: string;
  idcobro: number | null;
  periodo_haber: string | null;
  fecha_recepcion: string | null;
  diferencia_dias: number | null;
}

export interface CatalinasConciliacionFilaResult {
  archivo: string;
  fila_excel: number;
  dni: string;
  nombre: string | null;
  importe: number;
  fecha: string;
  prestador: string | null;
  categoria: CategoriaConciliacion;
  idcobro: number | null;
  periodo_haber_lote: string | null;
  estado_cobrodetalle: string;
  idprestamo: number | null;
  estado_prestamo_mv: string | null;
  cuota_asignada_periodo: string | null;
  cuotas_cubiertas: number;
  importe_absorbido_deuda: number;
  importe_sobrante: number;
  saldo_restante_prestamo_post: number | null;
  observacion: string;
}

export interface CatalinasPrestamoReconstruido {
  dni: string;
  nombre_persona: string | null;
  idprestamo: number;
  estado_prestamo_mv: string;
  importe_cuota: number;
  cuotas_impagas_inicial: number;
  saldo_mv_inicial: number;
  filas_imputadas_oracle: number;
  importe_imputado_oracle: number;
  filas_simuladas: number;
  importe_simulado: number;
  cuotas_impagas_residual: number;
  saldo_mv_residual: number;
  filas_sobrante: number;
  importe_sobrante: number;
}

export interface CatalinasConciliacionResumen {
  total_filas: number;
  total_importe_excel: number;
  imputadas_oracle: number;
  importe_imputado_oracle: number;
  falta_imputar_deuda: number;
  importe_falta_imputar_deuda: number;
  sobrante_saldado: number;
  importe_sobrante_saldado: number;
  sobrante_post_simulacion: number;
  importe_sobrante_post_simulacion: number;
  sin_prestamo: number;
  importe_sin_prestamo: number;
  saldo_mv_inicial_dnis: number;
  saldo_mv_residual_dnis: number;
}

export interface CatalinasConciliacionResponse {
  mv_ultima_actualizacion: string | null;
  lotes_detectados: CatalinasLoteDetectado[];
  resumen: CatalinasConciliacionResumen;
  filas: CatalinasConciliacionFilaResult[];
  prestamos_reconstruidos: CatalinasPrestamoReconstruido[];
}

export function etiquetaCategoriaConciliacion(cat: CategoriaConciliacion): string {
  switch (cat) {
    case 'IMPUTADO_ORACLE':
      return 'Ya imputado';
    case 'FALTA_IMPUTAR':
      return 'Pendiente de imputar (tiene deuda)';
    case 'SOBRANTE_SALDADO':
      return 'Posible sobrante (ya saldado)';
    case 'SOBRANTE_SIMULACION':
      return 'Excedente (deuda cubierta por rendiciones previas)';
    case 'SIN_PRESTAMO':
      return 'Sin préstamo Catalinas';
  }
}

export function claseBadgeCategoriaConciliacion(cat: CategoriaConciliacion): string {
  switch (cat) {
    case 'IMPUTADO_ORACLE':
      return 'reportes-estado reportes-estado-pagada';
    case 'FALTA_IMPUTAR':
      return 'reportes-estado reportes-estado-pendiente';
    case 'SOBRANTE_SALDADO':
    case 'SOBRANTE_SIMULACION':
    case 'SIN_PRESTAMO':
      return 'reportes-estado reportes-estado-vencida';
  }
}

export function construirTablaExcelConciliacionFilas(
  filas: CatalinasConciliacionFilaResult[]
): TablaReporte {
  return {
    titulo: 'Detalle Conciliación Catalinas',
    columnas: [
      { key: 'archivo', titulo: 'Archivo' },
      { key: 'fila_excel', titulo: 'Fila', tipo: 'numero' },
      { key: 'fecha', titulo: 'Fecha Excel', tipo: 'fecha' },
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre', titulo: 'Nombre Excel' },
      { key: 'importe', titulo: 'Importe Excel', tipo: 'dinero' },
      { key: 'categoria', titulo: 'Resultado Conciliación' },
      { key: 'idcobro', titulo: 'ID Cobro', tipo: 'numero' },
      { key: 'periodo_haber_lote', titulo: 'Período Lote' },
      { key: 'estado_cobrodetalle', titulo: 'Estado Cobrodetalle' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      { key: 'estado_prestamo_mv', titulo: 'Estado Préstamo MV' },
      { key: 'cuota_asignada_periodo', titulo: 'Cuota(s) Asignada(s)' },
      { key: 'importe_absorbido_deuda', titulo: 'Pendiente Imputar', tipo: 'dinero' },
      { key: 'importe_sobrante', titulo: 'Sobrante', tipo: 'dinero' },
      { key: 'saldo_restante_prestamo_post', titulo: 'Saldo Préstamo Post', tipo: 'dinero' },
      { key: 'observacion', titulo: 'Observación' },
    ],
    filas: filas.map((f) => ({
      archivo: f.archivo,
      fila_excel: f.fila_excel,
      fecha: f.fecha,
      dni: f.dni,
      nombre: f.nombre,
      importe: Math.round(f.importe * 100),
      categoria: etiquetaCategoriaConciliacion(f.categoria),
      idcobro: f.idcobro,
      periodo_haber_lote: f.periodo_haber_lote,
      estado_cobrodetalle: f.estado_cobrodetalle,
      idprestamo: f.idprestamo,
      estado_prestamo_mv: f.estado_prestamo_mv,
      cuota_asignada_periodo: f.cuota_asignada_periodo,
      importe_absorbido_deuda: Math.round(f.importe_absorbido_deuda * 100),
      importe_sobrante: Math.round(f.importe_sobrante * 100),
      saldo_restante_prestamo_post:
        f.saldo_restante_prestamo_post !== null
          ? Math.round(f.saldo_restante_prestamo_post * 100)
          : null,
      observacion: f.observacion,
    })),
  };
}

export function construirTablaExcelPrestamosReconstruidos(
  prestamos: CatalinasPrestamoReconstruido[]
): TablaReporte {
  return {
    titulo: 'Resumen Reconstruido por Préstamo',
    columnas: [
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre_persona', titulo: 'Persona' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      { key: 'estado_prestamo_mv', titulo: 'Estado MV' },
      { key: 'importe_cuota', titulo: 'Valor Cuota', tipo: 'dinero' },
      { key: 'cuotas_impagas_inicial', titulo: 'Impagas Inicial', tipo: 'numero' },
      { key: 'saldo_mv_inicial', titulo: 'Saldo MV Inicial', tipo: 'dinero' },
      { key: 'importe_imputado_oracle', titulo: 'Imputado Oracle', tipo: 'dinero' },
      { key: 'importe_simulado', titulo: 'Imputado Simulación', tipo: 'dinero' },
      { key: 'cuotas_impagas_residual', titulo: 'Impagas Residual', tipo: 'numero' },
      { key: 'saldo_mv_residual', titulo: 'Saldo MV Residual', tipo: 'dinero' },
      { key: 'importe_sobrante', titulo: 'Sobrante Acumulado', tipo: 'dinero' },
    ],
    filas: prestamos.map((p) => ({
      dni: p.dni,
      nombre_persona: p.nombre_persona,
      idprestamo: p.idprestamo,
      estado_prestamo_mv: p.estado_prestamo_mv,
      importe_cuota: Math.round(p.importe_cuota * 100),
      cuotas_impagas_inicial: p.cuotas_impagas_inicial,
      saldo_mv_inicial: Math.round(p.saldo_mv_inicial * 100),
      importe_imputado_oracle: Math.round(p.importe_imputado_oracle * 100),
      importe_simulado: Math.round(p.importe_simulado * 100),
      cuotas_impagas_residual: p.cuotas_impagas_residual,
      saldo_mv_residual: Math.round(p.saldo_mv_residual * 100),
      importe_sobrante: Math.round(p.importe_sobrante * 100),
    })),
  };
}
