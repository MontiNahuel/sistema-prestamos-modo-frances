import type { TablaReporte } from '../reportes/reportes';
import type {
  CatalinasExcelFilaInput,
  CatalinasLoteDetectado,
} from './catalinasConciliacion';

export type EstadoControlSimple = 'COBRADO' | 'NO_COBRADO';
export type SubestadoNoCobrado = 'IMPORTE_EXACTO' | 'DENTRO_FLEXIBLE' | 'ATENCION';

export interface CatalinasControlSimpleRequestPayload {
  filas: CatalinasExcelFilaInput[];
  periodo_oracle_override: string | null;
  haber_estricto: boolean;
  usar_margen_flexible: boolean;
  tolerancia_pct: number;
}

export interface CatalinasControlSimpleFilaResult {
  fila_excel: number;
  fecha: string;
  dni: string;
  nombre: string | null;
  importe: number;
  estado: EstadoControlSimple;
  cobrado_en_otro_periodo: boolean;
  subestado_flexible: SubestadoNoCobrado | null;
  importe_cercano: number | null;
  diferencia_importe: number | null;
  diferencia_pct: number | null;
  idcobro: number | null;
  periodo_haber_lote: string | null;
  fecha_recepcion_lote: string | null;
  idprestamo: number | null;
  cuota_periodo: string | null;
  numero_cuota: string | null;
  haber_imputacion_csv: string | null;
  importe_imputacion_csv: number | null;
  detalle_oracle: string;
}

export interface CatalinasControlSimpleResumen {
  archivo: string;
  total_filas: number;
  total_importe_excel: number;
  cobrados: number;
  importe_cobrados: number;
  cobrados_mismo_periodo: number;
  importe_cobrados_mismo_periodo: number;
  cobrados_otro_periodo: number;
  importe_cobrados_otro_periodo: number;
  no_cobrados: number;
  importe_no_cobrados: number;
  no_cobrados_importe_exacto: number;
  importe_no_cobrados_importe_exacto: number;
  no_cobrados_dentro_flexible: number;
  importe_no_cobrados_dentro_flexible: number;
  no_cobrados_atencion: number;
  importe_no_cobrados_atencion: number;
}

export interface CatalinasControlSimpleResponse {
  haber_estricto: boolean;
  usar_margen_flexible: boolean;
  tolerancia_pct: number;
  lotes_detectados: CatalinasLoteDetectado[];
  periodos_sin_lote: string[];
  periodos_posteriores_usados: string[];
  resumen: CatalinasControlSimpleResumen;
  filas: CatalinasControlSimpleFilaResult[];
}

export function etiquetaEstadoControlSimple(
  estado: EstadoControlSimple,
  cobradoEnOtroPeriodo = false,
  subestadoFlexible: SubestadoNoCobrado | null = null
): string {
  if (estado === 'COBRADO') {
    return cobradoEnOtroPeriodo ? 'Cobrado (otro período)' : 'Cobrado';
  }
  if (subestadoFlexible === 'IMPORTE_EXACTO') {
    return 'No cobrado (Importe exacto)';
  }
  if (subestadoFlexible === 'DENTRO_FLEXIBLE') {
    return 'No cobrado (Dentro del flexible)';
  }
  if (subestadoFlexible === 'ATENCION') {
    return 'No cobrado (Atención)';
  }
  return 'No cobrado';
}

export function claseBadgeEstadoControlSimple(
  estado: EstadoControlSimple,
  cobradoEnOtroPeriodo = false,
  _subestadoFlexible: SubestadoNoCobrado | null = null
): string {
  if (estado === 'COBRADO') {
    return cobradoEnOtroPeriodo
      ? 'reportes-estado reportes-estado-pendiente'
      : 'reportes-estado reportes-estado-pagada';
  }
  return 'reportes-estado reportes-estado-vencida';
}

export function construirTablaExcelControlSimple(
  filas: CatalinasControlSimpleFilaResult[]
): TablaReporte {
  return {
    titulo: 'Control Simple Excel Catalinas',
    columnas: [
      { key: 'fila_excel', titulo: 'Fila', tipo: 'numero' },
      { key: 'fecha', titulo: 'Fecha Excel', tipo: 'fecha' },
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre', titulo: 'Persona' },
      { key: 'importe', titulo: 'Importe', tipo: 'dinero' },
      { key: 'estado', titulo: 'Estado' },
      { key: 'importe_cercano', titulo: 'Importe Cercano', tipo: 'dinero' },
      { key: 'diferencia_pct', titulo: 'Dif. (%)', tipo: 'numero' },
      { key: 'idcobro', titulo: 'Lote (ID Cobro)', tipo: 'numero' },
      { key: 'periodo_haber_lote', titulo: 'Período Haber Lote' },
      { key: 'fecha_recepcion_lote', titulo: 'Fecha Recepción', tipo: 'fecha' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      { key: 'numero_cuota', titulo: 'Cuota' },
      { key: 'cuota_periodo', titulo: 'Período Cuota' },
      { key: 'detalle_oracle', titulo: 'Detalle / Error Oracle' },
    ],
    filas: filas.map((f) => ({
      fila_excel: f.fila_excel,
      fecha: f.fecha,
      dni: f.dni,
      nombre: f.nombre,
      importe: Math.round(f.importe * 100),
      estado: etiquetaEstadoControlSimple(
        f.estado,
        f.cobrado_en_otro_periodo,
        f.subestado_flexible
      ),
      importe_cercano: f.importe_cercano !== null ? Math.round(f.importe_cercano * 100) : null,
      diferencia_pct: f.diferencia_pct,
      idcobro: f.idcobro,
      periodo_haber_lote: f.periodo_haber_lote,
      fecha_recepcion_lote: f.fecha_recepcion_lote,
      idprestamo: f.idprestamo,
      numero_cuota: f.estado === 'COBRADO' ? (f.numero_cuota ?? '-') : '-',
      cuota_periodo: f.cuota_periodo,
      detalle_oracle: f.detalle_oracle,
    })),
  };
}

/** Selecciona solo filas No cobrado aplicables (Importe exacto o Dentro del flexible) con haber FIFO valido. */
export function filtrarFilasCsvImputacion(
  filas: CatalinasControlSimpleFilaResult[]
): CatalinasControlSimpleFilaResult[] {
  const vistos = new Set<string>();
  const salida: CatalinasControlSimpleFilaResult[] = [];
  for (const f of filas) {
    if (f.estado !== 'NO_COBRADO') continue;
    if (f.subestado_flexible !== 'IMPORTE_EXACTO' && f.subestado_flexible !== 'DENTRO_FLEXIBLE') {
      continue;
    }
    if (f.idprestamo === null || !f.haber_imputacion_csv || f.importe_imputacion_csv === null) {
      continue;
    }
    const clave = `${f.idprestamo}:${f.haber_imputacion_csv}`;
    if (vistos.has(clave)) continue;
    vistos.add(clave);
    salida.push(f);
  }
  return salida;
}

/** Genera CSV plano sin cabecera: idprestador,idprestamo,haber,importe (coma + punto decimal). */
export function construirCsvImputacionCatalinas(
  filas: CatalinasControlSimpleFilaResult[],
  idPrestador = 68
): string {
  const elegibles = filtrarFilasCsvImputacion(filas);
  return elegibles
    .map(
      (f) =>
        `${idPrestador},${f.idprestamo},${f.haber_imputacion_csv},${Number(
          f.importe_imputacion_csv
        ).toFixed(2)}`
    )
    .join('\r\n');
}

export function descargarCsvTexto(contenido: string, nombreArchivo: string): void {
  const blob = new Blob([contenido], { type: 'text/csv;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = nombreArchivo;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  URL.revokeObjectURL(url);
}
