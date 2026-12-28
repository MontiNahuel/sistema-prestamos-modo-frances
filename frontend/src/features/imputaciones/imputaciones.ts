/** Bancos habilitados; la clave es la que usa la API. */
export const BANCOS_IMPUTACION = {
  icbc: { nombre: 'ICBC', archivo: 'Archivo de respuesta (DebDirect)' },
};
export type BancoImputacion = keyof typeof BANCOS_IMPUTACION;

export type EstadoImputacion = 'LISTA' | 'INCOMPLETA' | 'NO_COINCIDE' | 'YA_RESPONDIDA' | 'NO_ESTA';

export interface ListaImputacion {
  numero: number;
  /** Número que trajo la respuesta del banco. */
  numero_banco: number;
  estado: EstadoImputacion;
  motivos: string[];
  vencimientos: string[];
  enviados: number | null;
  recibidos: number;
  importe_centavos: number;
  cobrados: number;
  cobrado_centavos: number;
  rechazados: number;
  resultados: { codigo: string; descripcion: string; registros: number; importe_centavos: number }[];
  sin_respuesta: { referencia: string; id_persona: number; cbu: string; cbu_valido: boolean; importe_centavos: number | null }[];
  huella: string;
}

export type EstadoCobro = 'PARA_IMPUTAR' | 'EN_ESPERA' | 'SEGUNDO_COBRO' | 'OTRA_LISTA' | 'REVISAR' | 'IMPUTADO';

/** Cobro del banco que CoopYa no tiene presentado, con la persona y la cuota propuestas. */
export interface CobroManual {
  clave: string;
  estado: EstadoCobro;
  motivo: string;
  lista_banco: number;
  referencia: string;
  id_persona_banco: number;
  cbu: string;
  vencimiento: string;
  importe_centavos: number;
  identificado_por: 'LISTA' | 'CBU_COOPYA' | 'PLANILLA' | null;
  id_persona: number | null;
  documento: string;
  nombre: string;
  id_cuota: number | null;
  haber: string | null;
  repetido_con: string;
}

export interface Destino {
  produccion: boolean;
  sitio: string;
  base: string;
}

export interface AnalisisImputacion {
  destino: Destino;
  registros: number;
  importe_centavos: number;
  cobrados: number;
  cobrado_centavos: number;
  listas: ListaImputacion[];
  cobros: CobroManual[];
}

export interface ResultadoImputacion {
  operacion: number;
  completa: boolean;
  mensaje: string;
  respuestas: number;
  imputados: number;
}

export interface ResultadoCobros {
  resultados: { clave: string; operacion: number | null; estado: 'APLICADA' | 'RECHAZADA' | 'INCIERTA' | 'OMITIDO'; mensaje: string }[];
  detenido: boolean;
}

export type EstadoOperacion = 'EN_CURSO' | 'APLICADA' | 'RECHAZADA' | 'INCIERTA';
export type TipoOperacion = 'LISTA' | 'LISTA_INCOMPLETA' | 'LISTA_COMPLETADA' | 'COBRO_MANUAL';

export interface Operacion {
  id: number;
  entorno: string;
  banco: string;
  tipo: TipoOperacion;
  estado: EstadoOperacion;
  lista_banco: number;
  lista_coopya: number | null;
  registros: number;
  cobrados: number;
  cobrado_centavos: number;
  detalle: string;
  archivo_nombre: string;
  archivo_sha256: string;
  usuario: string;
  respuesta: string | null;
  inicio: string;
  fin: string | null;
}

export interface OperacionDetalle extends Operacion {
  movimientos: {
    referencia: string; id_persona_banco: number; id_persona: number | null; cbu: string; vencimiento: string;
    importe_centavos: number; resultado: string; identificado_por: string | null; id_cuota: number | null;
    haber: string | null; id_movimiento: number | null; repetido_con: string | null;
  }[];
}

type Etiqueta = { titulo: string; clase: string };

export const ESTADOS_IMPUTACION: Record<EstadoImputacion, Etiqueta & { ayuda: string }> = {
  LISTA: { titulo: 'Lista para imputar', clase: 'reportes-estado-pagada', ayuda: 'El banco respondió todos los registros y coinciden con lo enviado.' },
  INCOMPLETA: { titulo: 'Incompleta', clase: 'reportes-estado-pendiente', ayuda: 'Todo lo que respondió el banco coincide. Elegí qué hacer con los registros que no respondió.' },
  NO_COINCIDE: { titulo: 'No coincide', clase: 'reportes-estado-vencida', ayuda: 'Hay diferencias con lo enviado. Revisala antes de hacer cualquier carga.' },
  YA_RESPONDIDA: { titulo: 'Con respuesta cargada', clase: '', ayuda: 'No se puede volver a imputar desde acá.' },
  NO_ESTA: { titulo: 'Sin presentación', clase: '', ayuda: 'CoopYa no tiene dónde imputarla. Sus cobros están en «Cobros manuales».' },
};

/** Código propio de los registros que el banco no respondió. */
export const NO_PROCESADO = 'NP';

export const ESTADOS_COBRO: Record<EstadoCobro, Etiqueta> = {
  PARA_IMPUTAR: { titulo: 'Para imputar', clase: 'reportes-estado-pagada' },
  EN_ESPERA: { titulo: 'En espera', clase: 'reportes-estado-pendiente' },
  SEGUNDO_COBRO: { titulo: 'Segundo cobro', clase: 'reportes-estado-vencida' },
  OTRA_LISTA: { titulo: 'Presentado con otro número', clase: 'reportes-estado-pendiente' },
  REVISAR: { titulo: 'Revisar', clase: 'reportes-estado-vencida' },
  IMPUTADO: { titulo: 'Ya imputado', clase: '' },
};

export const ESTADOS_OPERACION: Record<EstadoOperacion, Etiqueta> = {
  APLICADA: { titulo: 'Imputada', clase: 'reportes-estado-pagada' },
  INCIERTA: { titulo: 'Sin confirmar', clase: 'reportes-estado-pendiente' },
  EN_CURSO: { titulo: 'En curso', clase: 'reportes-estado-pendiente' },
  RECHAZADA: { titulo: 'No aplicada', clase: 'reportes-estado-vencida' },
};

export const TIPOS_OPERACION: Record<TipoOperacion, string> = {
  LISTA: 'Lista', LISTA_INCOMPLETA: 'Lista incompleta', LISTA_COMPLETADA: 'Lista completada con NP', COBRO_MANUAL: 'Cobro manual',
};

export const IDENTIFICACION: Record<string, string> = {
  LISTA: 'Lista de CoopYa', CBU_COOPYA: 'CBU en CoopYa', PLANILLA: 'Planilla',
};

/** Un renglón de la lista: lo que respondió el banco, o lo enviado que quedó sin respuesta. */
export interface RegistroLista {
  referencia: string;
  id_persona: number | null;
  id_persona_banco: number;
  documento: string;
  nombre: string;
  cbu: string;
  importe_centavos: number | null;
  resultado: string;
  descripcion: string;
  haber: string | null;
  estado_cuota: string | null;
}

export type GrupoRegistro = 'COBRADO' | 'RECHAZADO' | 'SIN_RESPUESTA';

export const GRUPOS_REGISTRO: Record<GrupoRegistro, Etiqueta> = {
  COBRADO: { titulo: 'Cobrados', clase: 'reportes-estado-pagada' },
  RECHAZADO: { titulo: 'Rechazados', clase: 'reportes-estado-vencida' },
  SIN_RESPUESTA: { titulo: 'Sin respuesta', clase: 'reportes-estado-pendiente' },
};

export const ESTADOS_CUOTA: Record<string, string> = {
  PAGADA: 'Pagada', EN_PROCESO: 'En proceso', PENDIENTE: 'Pendiente', RECHAZADA: 'Rechazada', INACTIVA: 'Inactiva',
};

export function grupoRegistro(registro: RegistroLista): GrupoRegistro {
  if (!registro.resultado) return 'SIN_RESPUESTA';
  return registro.resultado === 'OK' ? 'COBRADO' : 'RECHAZADO';
}

const normalizar = (texto: string) => texto.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase();

/** Filtra por resultado y por texto: cada palabra tiene que estar en algún dato del registro. */
export function filtrarRegistros(registros: RegistroLista[], grupo: GrupoRegistro | '', buscar: string): RegistroLista[] {
  const palabras = normalizar(buscar).split(/\s+/).filter(Boolean);
  return registros.filter(r => {
    if (grupo && grupoRegistro(r) !== grupo) return false;
    const datos = normalizar([r.id_persona, r.id_persona_banco, r.nombre, r.documento, r.cbu, r.referencia].join(' '));
    return palabras.every(p => datos.includes(p));
  });
}

/** Cobros que se envían en cada pedido; el servidor acepta hasta 10. */
export const COBROS_POR_ENVIO = 5;

const numero = new Intl.NumberFormat('es-AR');
const pesos = (centavos: number) => new Intl.NumberFormat('es-AR', { style: 'currency', currency: 'ARS' }).format(centavos / 100);

export function sePuedeImputar(lista: ListaImputacion): boolean {
  return lista.estado === 'LISTA' || lista.estado === 'INCOMPLETA';
}

export function nombreDestino(destino: Destino): string {
  return `${destino.produccion ? 'PRODUCCIÓN' : 'prueba'} (${destino.sitio} · ${destino.base})`;
}

/** Muestra un haber AAAA-MM como MM/AAAA. */
export function mesHaber(haber: string | null): string {
  return haber ? `${haber.slice(5)}/${haber.slice(0, 4)}` : '—';
}

/** Muestra la hora del servidor (UTC) en la hora de Argentina. */
export function fechaHora(valor: string): string {
  return new Date(valor).toLocaleString('es-AR', { timeZone: 'America/Argentina/Buenos_Aires', dateStyle: 'short', timeStyle: 'short' });
}

export function enGrupos<T>(valores: T[], tamano: number): T[][] {
  return Array.from({ length: Math.ceil(valores.length / tamano) }, (_, i) => valores.slice(i * tamano, (i + 1) * tamano));
}

/** Convierte una fecha AAAAMMDD del banco sin pasar por zonas horarias. */
export function fechaBanco(valor: string): string {
  return /^\d{8}$/.test(valor) ? `${valor.slice(6)}/${valor.slice(4, 6)}/${valor.slice(0, 4)}` : valor || '—';
}

/** Arma el envío del archivo; el servidor lo vuelve a controlar en cada operación. */
export function formularioImputacion(archivo: File, datos: {
  lista?: number; huella?: string; base?: string; completar?: boolean; claves?: string[]; planilla?: File | null;
} = {}): FormData {
  const form = new FormData();
  form.append('archivo', archivo);
  if (datos.planilla) form.append('planilla', datos.planilla);
  if (datos.lista !== undefined) form.append('lista', String(datos.lista));
  if (datos.huella !== undefined) form.append('huella', datos.huella);
  if (datos.base !== undefined) form.append('base', datos.base);
  if (datos.completar !== undefined) form.append('completar', String(datos.completar));
  datos.claves?.forEach(clave => form.append('claves', clave));
  return form;
}

export function nombreDescarga(lista?: number): string {
  return lista === undefined ? 'RESPUESTAS_ICBC_POR_LISTA.zip' : `RESPUESTA_${lista}.txt`;
}

/** Resume lo que se va a imputar para confirmarlo. */
export function textoConfirmacion(lista: ListaImputacion, destino: Destino, completar = false): string {
  const faltan = lista.sin_respuesta.length;
  const conCbu = lista.sin_respuesta.filter(r => r.cbu_valido).length;
  return `Vas a imputar la lista ${lista.numero} en CoopYa ${nombreDestino(destino)}.\n\n`
    + `Registros: ${lista.recibidos}\nCobrados: ${lista.cobrados} por ${pesos(lista.cobrado_centavos)}\nRechazados: ${lista.rechazados}\n`
    + (lista.numero !== lista.numero_banco ? `\nEl banco la devolvió con el número ${lista.numero_banco}: se corrige a ${lista.numero}.\n` : '')
    + (faltan ? `\nSin respuesta del banco: ${numero.format(faltan)}. ${completar ? `Se completan como no procesados (${NO_PROCESADO})` : 'No se envían'}.\n` : '')
    + (completar && conCbu ? `ATENCIÓN: ${numero.format(conCbu)} de ellos con CBU válido. Si el banco los cobra después, se registran a mano.\n` : '')
    + '\nEsta carga modifica la cuenta corriente y no se puede deshacer desde esta pantalla. ¿Continuar?';
}

/** Resume los cobros manuales elegidos para confirmarlos. */
export function textoConfirmacionCobros(cobros: CobroManual[], destino: Destino): string {
  const total = cobros.reduce((suma, c) => suma + c.importe_centavos, 0);
  const repetidos = cobros.filter(c => c.repetido_con).length;
  return `Vas a registrar ${numero.format(cobros.length)} ${cobros.length === 1 ? 'cobro manual' : 'cobros manuales'} por ${pesos(total)} en CoopYa ${nombreDestino(destino)}.\n`
    + (repetidos ? `\n${numero.format(repetidos)} también figuran cobrados en otra lista del archivo.\n` : '')
    + '\nCada uno es un pago en la cuenta corriente de la persona. ¿Continuar?';
}
