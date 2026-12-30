import type { TablaReporte } from '../reportes/reportes';
import type { CatalinasExcelFilaInput, CatalinasLoteDetectado } from './catalinasConciliacion';
import { etiquetaEstadoControlSimple, filtrarFilasCsvImputacion } from './catalinasControlSimple.ts';
import type { CatalinasControlSimpleFilaResult } from './catalinasControlSimple';
import type { LoteExcelCargado } from './catalinasExcelParser';

export type GrupoControlMultiple = 'COBRADO' | 'IMPUTABLE' | 'REVISAR';

export interface CatalinasControlMultipleRequestPayload {
  filas: CatalinasExcelFilaInput[];
  haber_estricto: boolean;
  tolerancia_pct: number;
}

export type TipoAvisoPartes = 'COMPLETA_CUOTA' | 'RESTO_PENDIENTE' | 'DIFERENCIA_REPETIDA';

/** Aviso para el operador sobre cuotas rendidas en partes. No cambia el grupo ni el CSV. */
export interface AvisoPartes {
  tipo: TipoAvisoPartes;
  texto: string;
  idprestamo: number;
  importe_cuota: number;
  numero_grupo: number | null;
  cuota_disponible: string | null;
  falta: number;
}

export const TITULO_AVISO: Record<TipoAvisoPartes, string> = {
  COMPLETA_CUOTA: 'Completa cuota',
  RESTO_PENDIENTE: 'Resto pendiente',
  DIFERENCIA_REPETIDA: 'Diferencia repetida',
};

export type FiltroAviso = 'todos' | 'SIN_AVISO' | 'CUOTA_DISPONIBLE' | TipoAvisoPartes;

/** Pago de Oracle deducido por importe. En "Revisar" puede ser de otra fila: decide el operador. */
export interface PagoAConfirmar {
  idcobro: number;
  idcobroreg: number;
  periodo_haber_lote: string;
  fecha_recepcion: string | null;
  idprestamo: number;
  haber_cuota: string | null;
  importe: number;
}

export type OrigenImputacion = 'CSV' | 'CONFIRMADA' | 'DESCARTADA';

/** Lo que dice el historial propio sobre la fila. */
export interface ImputacionRegistrada {
  operacion: string;
  origen: OrigenImputacion;
  usuario: string;
  fecha: string;
  en_oracle: boolean;
}

export interface RegistrarImputacionesPayload {
  origen: OrigenImputacion;
  filas: {
    archivo: string;
    fila_excel: number;
    fecha: string;
    dni: string;
    importe: number;
    idprestamo: number;
    haber_cuota: string | null;
    importe_imputado: number;
    idcobro: number | null;
    idcobroreg: number | null;
  }[];
}

export interface RegistrarImputacionesResponse {
  operacion: string;
  registradas: number;
}

export interface FilaControlMultiple extends CatalinasControlSimpleFilaResult {
  archivo: string;
  grupo: GrupoControlMultiple;
  posible_reenvio: boolean;
  aviso: AvisoPartes | null;
  pago_a_confirmar: PagoAConfirmar | null;
  imputacion: ImputacionRegistrada | null;
}

interface TotalGrupo {
  cantidad: number;
  importe: number;
}

interface TotalImputable extends TotalGrupo {
  importe_csv: number;
}

export interface ResumenControlMultiple {
  archivo: string;
  haberes: string[];
  total: TotalGrupo;
  cobrado: TotalGrupo;
  cobrado_otro_periodo: TotalGrupo;
  imputable_exacto: TotalImputable;
  imputable_flexible: TotalImputable;
  revisar: TotalGrupo;
}

export interface CatalinasControlMultipleResponse {
  haber_estricto: boolean;
  tolerancia_pct: number;
  lotes_detectados: CatalinasLoteDetectado[];
  periodos_sin_lote: string[];
  meses_sin_excel: string[];
  resumen: ResumenControlMultiple;
  archivos: ResumenControlMultiple[];
  filas: FilaControlMultiple[];
}

export type EstadoFiltroMultiple =
  | 'todos'
  | 'IMPORTE_EXACTO'
  | 'DENTRO_FLEXIBLE'
  | 'OTRO_PERIODO'
  | 'POSIBLE_REENVIO'
  | 'PAGO_A_CONFIRMAR'
  | 'EN_CSV';

export interface FiltrosControlMultiple {
  grupo: 'todos' | GrupoControlMultiple;
  archivo: string;
  estado: EstadoFiltroMultiple;
  aviso: FiltroAviso;
  busqueda: string;
}

export const FILTROS_MULTIPLE_INICIALES: FiltrosControlMultiple = {
  grupo: 'todos',
  archivo: '',
  estado: 'todos',
  aviso: 'todos',
  busqueda: '',
};

export const TITULO_GRUPO: Record<GrupoControlMultiple, string> = {
  IMPUTABLE: 'Listo para imputar',
  REVISAR: 'Revisar a ojo',
  COBRADO: 'Ya cobrado',
};

function redondear(n: number): number {
  return Math.round(n * 100) / 100;
}

/** De una carpeta sólo interesan los .xlsx: los CSV sueltos suelen ser imputaciones ya generadas. */
export function esExcelDeCarpeta(nombre: string): boolean {
  return /\.xlsx$/i.test(nombre) && !nombre.startsWith('~$');
}

/** Suma archivos nuevos, por haber: omite los de contenido idéntico y distingue los de igual nombre. */
export function integrarLotes(
  actuales: LoteExcelCargado[],
  nuevos: LoteExcelCargado[]
): { lotes: LoteExcelCargado[]; avisos: string[] } {
  const lotes = [...actuales];
  const avisos: string[] = [];
  for (const nuevo of nuevos) {
    const igual = lotes.find((l) => l.huella === nuevo.huella);
    if (igual) {
      avisos.push(`"${nuevo.archivo}" tiene el mismo contenido que "${igual.archivo}"; no se agregó.`);
      continue;
    }
    const base = nuevo.archivo.slice(0, 190);
    let archivo = base;
    for (let n = 2; lotes.some((l) => l.archivo === archivo); n += 1) archivo = `${base} (${n})`;
    lotes.push({ ...nuevo, archivo, filas: nuevo.filas.map((f) => ({ ...f, archivo })) });
  }
  lotes.sort(
    (a, b) =>
      a.fechasDetectadas[0].localeCompare(b.fechasDetectadas[0]) || a.archivo.localeCompare(b.archivo)
  );
  return { lotes, avisos };
}

/** Filas con misma persona, importe y mes en archivos distintos. Dentro de un archivo son válidas. */
export function detectarRepetidasEntreArchivos(
  lotes: LoteExcelCargado[]
): { filas: number; archivos: string[] } {
  const grupos = new Map<string, { filas: number; archivos: Set<string> }>();
  for (const fila of lotes.flatMap((l) => l.filas)) {
    const clave = `${fila.dni}|${fila.importe.toFixed(2)}|${fila.fecha.slice(0, 7)}`;
    const grupo = grupos.get(clave) ?? { filas: 0, archivos: new Set<string>() };
    grupo.filas += 1;
    grupo.archivos.add(fila.archivo);
    grupos.set(clave, grupo);
  }
  const repetidos = [...grupos.values()].filter((g) => g.archivos.size > 1);
  return {
    filas: repetidos.reduce((acc, g) => acc + g.filas, 0),
    archivos: [...new Set(repetidos.flatMap((g) => [...g.archivos]))].sort(),
  };
}

/** Tiene un pago que coincide, pero no se sabe si es suyo. */
export function pagoDudoso(f: FilaControlMultiple): boolean {
  return f.pago_a_confirmar !== null && f.grupo === 'REVISAR';
}

/** Salió en un CSV (o se confirmó) pero Oracle todavía no muestra el pago. */
export function enCsvSinAplicar(f: FilaControlMultiple): boolean {
  return f.imputacion !== null && !f.imputacion.en_oracle;
}

export function claveFila(f: { archivo: string; fila_excel: number }): string {
  return `${f.archivo}|${f.fila_excel}`;
}

/** Etiqueta de la columna Estado. */
export function etiquetaEstadoMultiple(f: FilaControlMultiple): string {
  if (f.posible_reenvio) return 'Posible reenvío';
  if (pagoDudoso(f)) return 'Pago por confirmar';
  if (enCsvSinAplicar(f)) return 'En CSV, sin aplicar';
  return etiquetaEstadoControlSimple(f.estado, f.cobrado_en_otro_periodo, f.subestado_flexible);
}

/** Datos para el historial. El CSV registra la cuota a imputar; los otros, el pago de Oracle. */
export function armarRegistro(
  origen: OrigenImputacion,
  filas: FilaControlMultiple[]
): RegistrarImputacionesPayload {
  return {
    origen,
    filas: filas.flatMap((f): RegistrarImputacionesPayload['filas'] => {
      const pago = f.pago_a_confirmar;
      const base = {
        archivo: f.archivo,
        fila_excel: f.fila_excel,
        fecha: f.fecha,
        dni: f.dni,
        importe: f.importe,
      };
      if (origen !== 'CSV') {
        if (!pago) return [];
        return [
          {
            ...base,
            idprestamo: pago.idprestamo,
            haber_cuota: pago.haber_cuota,
            importe_imputado: pago.importe,
            idcobro: pago.idcobro,
            idcobroreg: pago.idcobroreg,
          },
        ];
      }
      if (!f.idprestamo || !f.haber_imputacion_csv || f.importe_imputacion_csv === null) return [];
      return [
        {
          ...base,
          idprestamo: f.idprestamo,
          haber_cuota: f.haber_imputacion_csv,
          importe_imputado: f.importe_imputacion_csv,
          idcobro: null,
          idcobroreg: null,
        },
      ];
    }),
  };
}

export function filtrarFilasMultiple(
  filas: FilaControlMultiple[],
  filtros: FiltrosControlMultiple
): FilaControlMultiple[] {
  const term = filtros.busqueda.trim().toLowerCase();
  return filas.filter((f) => {
    if (filtros.grupo !== 'todos' && f.grupo !== filtros.grupo) return false;
    if (filtros.archivo && f.archivo !== filtros.archivo) return false;
    if (filtros.estado === 'OTRO_PERIODO' && !f.cobrado_en_otro_periodo) return false;
    if (filtros.estado === 'POSIBLE_REENVIO' && !f.posible_reenvio) return false;
    if (filtros.estado === 'PAGO_A_CONFIRMAR' && !pagoDudoso(f)) return false;
    if (filtros.estado === 'EN_CSV' && !enCsvSinAplicar(f)) return false;
    if (
      (filtros.estado === 'IMPORTE_EXACTO' || filtros.estado === 'DENTRO_FLEXIBLE') &&
      f.subestado_flexible !== filtros.estado
    ) {
      return false;
    }
    if (filtros.aviso === 'SIN_AVISO' && f.aviso) return false;
    if (filtros.aviso === 'CUOTA_DISPONIBLE' && !f.aviso?.cuota_disponible) return false;
    if (filtros.aviso in TITULO_AVISO && f.aviso?.tipo !== filtros.aviso) return false;
    if (!term) return true;
    return [f.dni, f.nombre, f.idprestamo, f.idcobro, f.archivo, f.detalle_oracle].some((v) =>
      String(v ?? '').toLowerCase().includes(term)
    );
  });
}

/** Totales de avisos para mostrarle al operador sin que tenga que buscarlos. */
export function resumirAvisos(filas: FilaControlMultiple[]): {
  grupos: number;
  gruposDisponibles: number;
  pendientes: number;
  faltaPendiente: number;
  repetidas: number;
} {
  const avisos = filas.flatMap((f) => (f.aviso ? [f.aviso] : []));
  const completan = avisos.filter((a) => a.tipo === 'COMPLETA_CUOTA');
  const pendientes = avisos.filter((a) => a.tipo === 'RESTO_PENDIENTE');
  return {
    grupos: new Set(completan.map((a) => a.numero_grupo)).size,
    gruposDisponibles: new Set(
      completan.filter((a) => a.cuota_disponible).map((a) => a.numero_grupo)
    ).size,
    pendientes: pendientes.length,
    faltaPendiente: redondear(pendientes.reduce((acc, a) => acc + a.falta, 0)),
    repetidas: avisos.filter((a) => a.tipo === 'DIFERENCIA_REPETIDA').length,
  };
}

/** Filas que van al CSV: sólo las listas para imputar dentro de lo filtrado. */
export function filasParaCsv(filas: FilaControlMultiple[]): {
  filas: FilaControlMultiple[];
  importe: number;
} {
  const elegibles = filtrarFilasCsvImputacion(
    filas.filter((f) => f.grupo === 'IMPUTABLE')
  ) as FilaControlMultiple[];
  return {
    filas: elegibles,
    importe: redondear(elegibles.reduce((acc, f) => acc + (f.importe_imputacion_csv ?? 0), 0)),
  };
}

/** Nombre según lo exportado: el del Excel si es uno solo, o la cantidad de archivos. */
export function nombreExportacion(prefijo: string, filas: FilaControlMultiple[], fecha: Date): string {
  const archivos = [...new Set(filas.map((f) => f.archivo))];
  if (archivos.length === 1) return `${prefijo}_${archivos[0].replace(/\.(xlsx|csv|txt)/i, '')}`;
  const dia = [fecha.getFullYear(), fecha.getMonth() + 1, fecha.getDate()]
    .map((n) => String(n).padStart(2, '0'))
    .join('-');
  return `${prefijo}_${archivos.length}_archivos_${dia}`;
}

/** Relación entre la cuota que se va a imputar y el mes que informa el Excel. */
export function relacionCuotaHaber(
  fila: FilaControlMultiple
): 'mismo mes' | 'cuota anterior' | 'cuota posterior' | null {
  if (!fila.haber_imputacion_csv) return null;
  const haber = fila.fecha.slice(0, 7).replace('-', '');
  if (fila.haber_imputacion_csv === haber) return 'mismo mes';
  return fila.haber_imputacion_csv < haber ? 'cuota anterior' : 'cuota posterior';
}

export function construirTablaGrupo(
  grupo: GrupoControlMultiple,
  filas: FilaControlMultiple[]
): TablaReporte {
  const imputable = grupo === 'IMPUTABLE';
  return {
    titulo: TITULO_GRUPO[grupo],
    columnas: [
      { key: 'archivo', titulo: 'Archivo' },
      { key: 'fila_excel', titulo: 'Fila', tipo: 'numero' },
      { key: 'fecha', titulo: 'Fecha Excel', tipo: 'fecha' },
      { key: 'dni', titulo: 'DNI' },
      { key: 'nombre', titulo: 'Persona' },
      { key: 'importe', titulo: 'Importe Excel', tipo: 'dinero' },
      { key: 'estado', titulo: 'Estado' },
      { key: 'idprestamo', titulo: 'ID Préstamo', tipo: 'numero' },
      ...(imputable
        ? ([
            { key: 'haber_imputacion_csv', titulo: 'Cuota a imputar' },
            { key: 'importe_imputacion_csv', titulo: 'Importe a imputar', tipo: 'dinero' },
            { key: 'relacion', titulo: 'Cuota vs. haber' },
          ] as TablaReporte['columnas'])
        : ([
            { key: 'cuota_periodo', titulo: 'Período Cuota' },
            { key: 'importe_cercano', titulo: 'Importe Cercano', tipo: 'dinero' },
          ] as TablaReporte['columnas'])),
      { key: 'diferencia_pct', titulo: 'Dif. (%)', tipo: 'numero' },
      { key: 'idcobro', titulo: 'Lote (ID Cobro)', tipo: 'numero' },
      { key: 'detalle_oracle', titulo: 'Detalle / Error Oracle' },
      { key: 'aviso', titulo: 'Aviso' },
    ],
    filas: filas
      .filter((f) => f.grupo === grupo)
      .map((f) => ({
        archivo: f.archivo,
        fila_excel: f.fila_excel,
        fecha: f.fecha,
        dni: f.dni,
        nombre: f.nombre,
        importe: Math.round(f.importe * 100),
        estado: etiquetaEstadoMultiple(f),
        idprestamo: f.idprestamo,
        haber_imputacion_csv: f.haber_imputacion_csv,
        importe_imputacion_csv:
          f.importe_imputacion_csv !== null ? Math.round(f.importe_imputacion_csv * 100) : null,
        relacion: relacionCuotaHaber(f),
        cuota_periodo: f.cuota_periodo ?? '-',
        importe_cercano: f.importe_cercano !== null ? Math.round(f.importe_cercano * 100) : '-',
        diferencia_pct: f.diferencia_pct ?? 0,
        idcobro: f.idcobro ?? '-',
        detalle_oracle: f.detalle_oracle,
        aviso: f.aviso ? `${TITULO_AVISO[f.aviso.tipo]}: ${f.aviso.texto}` : '-',
      })),
  };
}
