import type { TablaReporte } from '../reportes/reportes';
import type { LoteExcelCargado } from './catalinasExcelParser';

export type EstadoCuenta =
  | 'CIERRA'
  | 'A_CONFIRMAR'
  | 'CON_DIFERENCIA'
  | 'POR_IMPUTAR'
  | 'RENDIDO_SIN_CUOTA'
  | 'APLICADO_SIN_FILA'
  | 'REVISAR';

export interface FilaCuenta {
  archivo: string;
  fila_excel: number;
  fecha: string;
  importe: number;
  situacion: 'PAGADA' | 'PAGADA_EN_PARTE' | 'EN_CSV' | 'PROPUESTA' | 'SIN_CUOTA';
  certeza:
    | 'HISTORIAL'
    | 'MISMO_MES'
    | 'DEDUCIDO'
    | 'PARTES'
    | 'FLEXIBLE'
    | 'ANTERIOR'
    | 'TIPEO'
    | null;
  propuesta: 'EXACTA' | 'PARTES' | 'FLEXIBLE' | 'PARCIAL' | 'RESTO' | null;
  detalle: string;
}

export interface PagoCuenta {
  idcobro: number;
  idcobroreg: number;
  haber_lote: string;
  recibido: string;
  importe: number;
  situacion: 'CON_FILA' | 'SIN_FILA' | 'ESPERA_EXCEL';
  detalle: string;
}

export interface CuotaCuenta {
  idprestamo: number;
  haber_cuota: string;
  importe: number;
  saldo: number;
  pagos: PagoCuenta[];
  propuesto: number;
}

export interface MesCuenta {
  mes: string;
  rendido: number;
  aplicado: number;
  sin_excel: boolean;
}

export interface PersonaCuenta {
  dni: string;
  nombre: string;
  estado: EstadoCuenta;
  rendido: number;
  aplicado: number;
  diferencia: number;
  espera_excel: number;
  propuesto: number;
  avisos: string[];
  meses: MesCuenta[];
  filas: FilaCuenta[];
  cuotas: CuotaCuenta[];
}

export interface CuentaCorrienteResponse {
  personas: PersonaCuenta[];
  resumen: { estado: EstadoCuenta; personas: number; diferencia: number }[];
  meses_sin_excel: string[];
}

export interface RendicionResumen {
  id: number;
  archivo: string;
  periodo: string;
  cantidad_filas: number;
  importe: number;
  usuario: string;
  creado_en: string;
}

export interface GuardarRendicionesPayload {
  archivos: {
    archivo: string;
    filas: LoteExcelCargado['filas'];
    si_existe?: 'REEMPLAZAR' | 'SUMAR';
  }[];
}

export interface ResultadoGuardado {
  archivo: string;
  periodo: string;
  resultado: 'GUARDADO' | 'REPETIDO' | 'A_DEFINIR';
  existentes: string[];
}

export const TITULO_ESTADO: Record<EstadoCuenta, string> = {
  CIERRA: 'Cierra',
  A_CONFIRMAR: 'Cierra, pago por confirmar',
  CON_DIFERENCIA: 'Cierra con diferencia',
  POR_IMPUTAR: 'Falta imputar',
  RENDIDO_SIN_CUOTA: 'Rendido sin cuota',
  APLICADO_SIN_FILA: 'Pago sin fila',
  REVISAR: 'Sobran filas y pagos',
};

export type GrupoCuenta = 'CIERRAN' | 'CONFIRMAR' | 'SIN_IMPUTAR' | 'PAGOS_SIN_EXPLICAR';

/** Cada estado cae en una sola tarjeta, así las cantidades suman el total. */
export const GRUPOS_CUENTA: { id: GrupoCuenta; titulo: string; ayuda: string; estados: EstadoCuenta[] }[] = [
  {
    id: 'CIERRAN',
    titulo: 'Cierran',
    ayuda: 'Todo lo rendido tiene su pago',
    estados: ['CIERRA'],
  },
  {
    id: 'CONFIRMAR',
    titulo: 'Cierran, a confirmar',
    ayuda: 'Pagos anteriores a la rendición o diferencias chicas',
    estados: ['A_CONFIRMAR', 'CON_DIFERENCIA'],
  },
  {
    id: 'SIN_IMPUTAR',
    titulo: 'Rendido sin imputar',
    ayuda: 'Huarpes rindió más de lo aplicado',
    estados: ['POR_IMPUTAR', 'RENDIDO_SIN_CUOTA'],
  },
  {
    id: 'PAGOS_SIN_EXPLICAR',
    titulo: 'Pagos sin explicar',
    ayuda: 'Hay pagos en Oracle que ninguna fila explica',
    estados: ['APLICADO_SIN_FILA', 'REVISAR'],
  },
];

export interface FiltrosCuenta {
  grupo: GrupoCuenta | 'todos';
  estado: EstadoCuenta | 'todos';
  busqueda: string;
}

export const FILTROS_CUENTA_INICIALES: FiltrosCuenta = { grupo: 'todos', estado: 'todos', busqueda: '' };

export function filtrarPersonas(personas: PersonaCuenta[], filtros: FiltrosCuenta): PersonaCuenta[] {
  const estados = GRUPOS_CUENTA.find((g) => g.id === filtros.grupo)?.estados;
  const q = filtros.busqueda.trim().toLowerCase();
  return personas.filter(
    (p) =>
      (!estados || estados.includes(p.estado)) &&
      (filtros.estado === 'todos' || p.estado === filtros.estado) &&
      (!q ||
        p.nombre.toLowerCase().includes(q) ||
        p.dni.includes(q) ||
        p.cuotas.some((c) => String(c.idprestamo) === q || c.pagos.some((x) => String(x.idcobro) === q)))
  );
}

export function etiquetaFila(f: FilaCuenta): string {
  if (f.situacion === 'PAGADA_EN_PARTE') return 'Pagada en parte';
  if (f.situacion === 'EN_CSV') return 'En CSV, sin aplicar';
  if (f.situacion === 'SIN_CUOTA') return 'Sin cuota';
  if (f.situacion === 'PROPUESTA') return f.propuesta === 'PARCIAL' ? 'Pago parcial' : 'Falta imputar';
  switch (f.certeza) {
    case 'ANTERIOR':
      return 'Pagada antes de rendirse';
    case 'TIPEO':
      return 'Pagada con otro importe';
    case 'FLEXIBLE':
      return 'Pagada con diferencia';
    default:
      return 'Pagada';
  }
}

/** Lo que una persona tiene que mirar: el resto ya encajó. */
export function filaParaMirar(f: FilaCuenta): boolean {
  return f.situacion !== 'PAGADA' || ['ANTERIOR', 'TIPEO', 'FLEXIBLE'].includes(f.certeza ?? '');
}

export function cuotaParaMirar(c: CuotaCuenta): boolean {
  const pagado = c.pagos.reduce((suma, p) => suma + p.importe, 0);
  return c.saldo > 0 || pagado - c.importe > 1 || c.pagos.some((p) => p.situacion === 'SIN_FILA');
}

export function formatearHaber(periodo: string): string {
  return periodo.length === 6 ? `${periodo.slice(0, 4)}-${periodo.slice(4)}` : periodo;
}

const centavos = (n: number) => Math.round(n * 100);

/** Hojas del Excel de revisión: personas, filas y pagos que no encajaron. */
export function construirTablasCuenta(personas: PersonaCuenta[]): TablaReporte[] {
  return [
    {
      titulo: 'Personas',
      columnas: [
        { key: 'dni', titulo: 'DNI' },
        { key: 'nombre', titulo: 'Persona' },
        { key: 'estado', titulo: 'Estado' },
        { key: 'rendido', titulo: 'Rendido', tipo: 'dinero' },
        { key: 'aplicado', titulo: 'Aplicado', tipo: 'dinero' },
        { key: 'diferencia', titulo: 'Rendido menos aplicado', tipo: 'dinero' },
        { key: 'propuesto', titulo: 'Entraría en cuotas impagas', tipo: 'dinero' },
        { key: 'espera', titulo: 'Pagos de meses sin Excel', tipo: 'dinero' },
        { key: 'avisos', titulo: 'Avisos' },
      ],
      filas: personas.map((p) => ({
        dni: p.dni,
        nombre: p.nombre,
        estado: TITULO_ESTADO[p.estado],
        rendido: centavos(p.rendido),
        aplicado: centavos(p.aplicado),
        diferencia: centavos(p.diferencia),
        propuesto: centavos(p.propuesto),
        espera: centavos(p.espera_excel),
        avisos: p.avisos.join(' ') || '-',
      })),
    },
    {
      titulo: 'Filas a mirar',
      columnas: [
        { key: 'dni', titulo: 'DNI' },
        { key: 'nombre', titulo: 'Persona' },
        { key: 'archivo', titulo: 'Excel' },
        { key: 'fila', titulo: 'Fila', tipo: 'numero' },
        { key: 'fecha', titulo: 'Fecha Excel', tipo: 'fecha' },
        { key: 'importe', titulo: 'Importe', tipo: 'dinero' },
        { key: 'situacion', titulo: 'Situación' },
        { key: 'detalle', titulo: 'Detalle' },
      ],
      filas: personas.flatMap((p) =>
        p.filas.filter(filaParaMirar).map((f) => ({
          dni: p.dni,
          nombre: p.nombre,
          archivo: f.archivo,
          fila: f.fila_excel,
          fecha: f.fecha,
          importe: centavos(f.importe),
          situacion: etiquetaFila(f),
          detalle: f.detalle,
        }))
      ),
    },
    {
      titulo: 'Pagos sin fila',
      columnas: [
        { key: 'dni', titulo: 'DNI' },
        { key: 'nombre', titulo: 'Persona' },
        { key: 'idcobro', titulo: 'Lote (idcobro)' },
        { key: 'idcobroreg', titulo: 'Registro (idcobroreg)' },
        { key: 'haber', titulo: 'Haber del lote' },
        { key: 'recibido', titulo: 'Recibido', tipo: 'fecha' },
        { key: 'idprestamo', titulo: 'Préstamo' },
        { key: 'cuota', titulo: 'Cuota' },
        { key: 'importe', titulo: 'Importe aplicado', tipo: 'dinero' },
        { key: 'detalle', titulo: 'Detalle' },
      ],
      filas: personas.flatMap((p) =>
        p.cuotas.flatMap((c) =>
          c.pagos
            .filter((x) => x.situacion === 'SIN_FILA')
            .map((x) => ({
              dni: p.dni,
              nombre: p.nombre,
              idcobro: String(x.idcobro),
              idcobroreg: String(x.idcobroreg),
              haber: formatearHaber(x.haber_lote),
              recibido: x.recibido,
              idprestamo: String(c.idprestamo),
              cuota: formatearHaber(c.haber_cuota),
              importe: centavos(x.importe),
              detalle: x.detalle,
            }))
        )
      ),
    },
  ];
}
