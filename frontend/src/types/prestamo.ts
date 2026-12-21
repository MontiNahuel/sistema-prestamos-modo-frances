export type EstadoPrestamo = 'ACTIVO' | 'FINALIZADO' | 'CANCELADO' | 'MORA';
export type EstadoCuota = 'PENDIENTE' | 'PAGADA' | 'VENCIDA';

export interface CobroBancario {
  fecha_cobro: string;
  banco: string;
  cobrado_centavos: number;
  capital_centavos: number;
  interes_centavos: number;
  iva_centavos: number;
  costo_operativo_centavos: number;
  saldo_cuota_centavos: number;
}

export interface CobroManual {
  cuota_numero: number;
  fecha_registro: string;
  monto_centavos: number;
}

export interface CuotaPrestamo {
  id: string;
  numero_cuota: number;
  fecha_vencimiento: string | null;
  saldo_inicial_centavos: number;
  capital_centavos: number;
  interes_centavos: number;
  iva_interes_centavos: number;
  costo_operativo_centavos?: number;
  cuota_pura_centavos: number;
  cuota_total_centavos: number;
  saldo_final_centavos: number;
  estado: EstadoCuota;
  fecha_pago: string | null;
  monto_pagado_centavos: number;
  cobros_bancarios?: CobroBancario[];
}

export interface PrestamoLineaSnapshot {
  prestamo_id: string;
  linea_id: number;
  linea_codigo: string;
  linea_nombre: string;
  motor_id: number;
  motor_nombre: string;
  tasa_catalogo_vigente: number;
  alicuota_iva: number;
  monto_minimo_centavos: number;
  monto_maximo_centavos: number;
  plazo_minimo_meses: number;
  plazo_maximo_meses: number;
  reglas_motor_json: any;
  fecha_snapshot: string;
}

export interface Prestamo {
  id: string;
  numero_prestamo: number;
  persona_id: number;
  persona_nombre: string;
  persona_doc: string;
  monto_solicitado_centavos: number;
  plazo_meses: number;
  tna_pactada: number;
  tem_pactada: number;
  alicuota_iva: number;
  costo_operativo_tipo?: string;
  costo_operativo_centavos?: number;
  costo_operativo_porcentaje?: number;
  total_capital_centavos: number;
  total_interes_centavos: number;
  total_iva_centavos: number;
  total_costo_operativo_centavos?: number;
  total_a_pagar_centavos: number;
  cft_tna?: number;
  cft_tea?: number;
  saldo_deudor_actual_centavos: number;
  estado: EstadoPrestamo;
  fecha_alta: string;
  observaciones: string | null;
  cuotas?: CuotaPrestamo[];
  cobros_manuales?: CobroManual[];
  linea_snapshot?: PrestamoLineaSnapshot;
}

export interface PrestamoCreate {
  persona_id: number;
  persona_nombre: string;
  persona_doc?: string;
  cbu?: string;
  banco_id?: number;
  monto_solicitado_centavos: number;
  plazo_meses: number;
  tna_pactada: number;
  alicuota_iva: number;
  linea_id?: number;
  motor_id?: number;
  fecha_primer_vencimiento?: string;
  observaciones?: string;
  costo_operativo_tipo?: 'FIJO' | 'PORCENTAJE';
  costo_operativo_centavos?: number;
  costo_operativo_porcentaje?: number;
  incluir_cuota_social?: boolean;
  cuota_social_centavos?: number;
}
