import type { Reporte } from './reportes';

export interface Cobrado {
  prestador?: string | null;
  periodo_lote?: string | null;
  importe_cuota_centavos?: number | null;
  propietario?: string | null;
  tipo_operacion?: string | null;
  nombre?: string | null;
  apellido?: string | null;
  tipo_cobro?: string | null;
  capital_centavos?: number | null;
  interes_centavos?: number | null;
  iva_centavos?: number | null;
  ajuste_centavos?: number | null;
  recargo_centavos?: number | null;
  fuente_cobro: string;
  banco: string;
  lista_cobro: string;
  id_lista: number;
  importe_cobrado_centavos: number;
  cuota_social_centavos: number | null;
  id_cobro: number;
  id_registro: number;
  idprestamo: number;
  comprobante_afip?: string | null;
  numero_comprobante?: string | null;
  tipo_comprobante?: string | null;
  estado_facturacion?: string | null;
  id_cobro_contable?: number | null;
  id_registro_contable?: number | null;
  estado_cruce?: string | null;
  idcuota: number;
  periodohaber: string;
  fechageneracion: string;
  fecha_aplicacion: string | null;
  fecha_movimiento: string | null;
  codigo_respuesta?: string | null;
  estado_presentacion?: string | null;
  motivo_respuesta?: string | null;
  fecha_respuesta?: string | null;
  dni: string | null;
  numero_cuenta: string | null;
  tipo_producto: string | null;
  plan_producto: string | null;
  importe_aplicado_centavos: number | null;
  id_movimiento: number | null;
  reversiones_mes: number | null;
  primera_reversion_mes: string | null;
  ultima_reversion_mes: string | null;
  importe_revertido_mes_centavos: number | null;
  reversiones_sin_atribuir: number | null;
  tipo_prestamo: string;
}

export function formatearFechaCobrado(valor: string): string {
  const iso = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}:\d{2}(?::\d{2})?))?/.exec(valor);
  if (!iso) return valor;
  const [, anio, mes, dia, hora] = iso;
  const fecha = `${dia}/${mes}/${anio}`;
  return hora && !/^00:00(?::00)?$/.test(hora) ? `${fecha} ${hora}` : fecha;
}

/** Filtra y agrega exactamente el snapshot de respuestas exitosas consultado. */
export function reporteCobrados(filas: Cobrado[], lista = ''): Reporte {
  const detalle = filas.filter(f => !lista || f.lista_cobro === lista);
  const grupos = new Map<string, { lista: string; registros: number; cobrado: number }>();
  for (const fila of detalle) {
    const grupo = grupos.get(fila.lista_cobro) ?? { lista: fila.lista_cobro, registros: 0, cobrado: 0 };
    grupo.registros++;
    grupo.cobrado += fila.importe_cobrado_centavos;
    grupos.set(fila.lista_cobro, grupo);
  }
  const resumen = [...grupos.values()];
  return {
    titulo: 'Revisar cobrados',
    columnas: [
      { key: 'dni', titulo: 'DNI' },
      { key: 'numero_cuenta', titulo: 'N.º de cuenta' },
      { key: 'fecha_aplicacion', titulo: 'Fecha de aplicación', tipo: 'fecha-hora' },
      { key: 'fecha_movimiento', titulo: 'Fecha de movimiento', tipo: 'fecha-hora' },
      { key: 'importe_cobrado_centavos', titulo: 'Monto cobrado', tipo: 'dinero' },
      { key: 'idprestamo', titulo: 'ID préstamo', tipo: 'numero' },
      { key: 'prestador', titulo: 'Prestador' },
      { key: 'comprobante_afip', titulo: 'Comprobante AFIP' },
      { key: 'numero_comprobante', titulo: 'N.º de factura / comprobante' },
      { key: 'tipo_comprobante', titulo: 'Tipo de comprobante' },
      { key: 'estado_facturacion', titulo: 'Estado de facturación' },
      { key: 'id_cobro_contable', titulo: 'ID cobro contable', tipo: 'numero' },
      { key: 'id_registro_contable', titulo: 'ID registro contable', tipo: 'numero' },
      { key: 'codigo_respuesta', titulo: 'Código de respuesta' },
      { key: 'estado_presentacion', titulo: 'Estado de presentación' },
      { key: 'motivo_respuesta', titulo: 'Motivo informado' },
      { key: 'fecha_respuesta', titulo: 'Recepción de respuesta', tipo: 'fecha-hora' },
      { key: 'tipo_producto', titulo: 'Tipo de producto' },
      { key: 'plan_producto', titulo: 'Plan del producto' },
      { key: 'importe_aplicado_centavos', titulo: 'Monto aplicado', tipo: 'dinero' },
      { key: 'cuota_social_centavos', titulo: 'Cuota social verificada', tipo: 'dinero' },
      { key: 'idcuota', titulo: 'Cuota', tipo: 'numero' },
      { key: 'estado_cruce', titulo: 'Cruce con cuenta corriente' },
      { key: 'reversiones_mes', titulo: 'Reversión del mismo mes', tipo: 'numero' },
      { key: 'importe_revertido_mes_centavos', titulo: 'Revertido del asiento', tipo: 'dinero' },
      { key: 'primera_reversion_mes', titulo: 'Primera reversión del mes', tipo: 'fecha-hora' },
      { key: 'ultima_reversion_mes', titulo: 'Última reversión del mes', tipo: 'fecha-hora' },
      { key: 'id_movimiento', titulo: 'ID movimiento contable', tipo: 'numero' },
      { key: 'lista_cobro', titulo: 'Lista recuperada' },
      { key: 'banco', titulo: 'Banco / canal' },
      { key: 'periodohaber', titulo: 'Período haber' },
      { key: 'fechageneracion', titulo: 'Generación', tipo: 'fecha-hora' },
      { key: 'tipo_prestamo', titulo: 'Tipo de préstamo' },
      { key: 'fuente_cobro', titulo: 'Origen' },
      { key: 'id_lista', titulo: 'ID lista', tipo: 'numero' },
      { key: 'id_cobro', titulo: 'ID cobro', tipo: 'numero' },
      { key: 'id_registro', titulo: 'ID registro', tipo: 'numero' },
    ],
    filas: detalle.map(f => ({ ...f })),
    resumen: [
      { titulo: 'Respuestas cobradas', valor: detalle.length },
      { titulo: 'Listas', valor: grupos.size },
      { titulo: 'Total cobrado', valor: resumen.reduce((t, r) => t + r.cobrado, 0), dinero: true },
    ],
    anexos: [{ titulo: 'Cobrado por lista', columnas: [
      { key: 'lista', titulo: 'Lista' },
      { key: 'registros', titulo: 'Respuestas', tipo: 'numero' },
      { key: 'cobrado', titulo: 'Cobrado', tipo: 'dinero' },
    ], filas: resumen }],
    notas: [
      'Para Débito Directo (MP), se usa el importe ajustado del registro OK o el importe de la respuesta OK vinculada a la presentación. El período haber corresponde a la lista e incluye cuotas de períodos anteriores.',
      'En BNA se suman los importes de respuestas con código 0 verificadas en la vista de mora.',
      'Desde y Hasta filtran la generación de la presentación. Las fechas de aplicación y de movimiento se muestran en columnas separadas cuando están disponibles.',
      'Al excluir cuota social se descuenta del cobrado el componente que se pudo verificar en Oracle.',
      'El total aplicado suma cada asiento verificable una sola vez.',
      'Si la cuota tiene varios pagos posibles, la reversión queda por revisar.',
      'Detalle y resumen corresponden a la misma consulta y lista seleccionada. Excel incluye todo el resultado, no sólo la página visible.',
    ],
    advertencias: [],
  };
}
