import type { TablaReporte } from '../reportes/reportes';

export type ModoBusquedaAmsesa = 'documento_nro' | 'idsocio';

export interface ParsearExcelAmsesaResponse {
  archivo: string;
  modo: ModoBusquedaAmsesa;
  columna_requerida: string;
  total_filas_validas: number;
  valores_unicos: string[];
  duplicados_en_archivo: number;
  filas_invalidas: string[];
}

export interface AmsesaPersonaItem {
  valor_buscado: string;
  id_persona: number;
  idsocio: number | null;
  documento_nro: string | null;
  cuil: string | null;
  apellido: string | null;
  nombre: string | null;
  fechanacimiento: string | null;
  fechaalta: string | null;
  fechabaja: string | null;
  idestadopersona: number | null;
  mail: string | null;
  telefono_nro: string | null;
}

export interface AmsesaNoEncontradoItem {
  valor_buscado: string;
  motivo: string;
}

export interface AmsesaResumen {
  total_buscados: number;
  normales_filas: number;
  repetidos_filas: number;
  repetidos_claves: number;
  no_encontrados: number;
}

export interface AmsesaBuscarPersonasResponse {
  modo: ModoBusquedaAmsesa;
  resumen: AmsesaResumen;
  normales: AmsesaPersonaItem[];
  repetidos: AmsesaPersonaItem[];
  no_encontrados: AmsesaNoEncontradoItem[];
}

export type ColumnaAmsesaKey =
  | 'id_persona'
  | 'documento_nro'
  | 'idsocio'
  | 'apellido'
  | 'nombre'
  | 'cuil'
  | 'fechanacimiento'
  | 'fechaalta'
  | 'fechabaja'
  | 'idestadopersona'
  | 'mail'
  | 'telefono_nro'
  | 'valor_buscado';

export interface DefinicionColumnaAmsesa {
  key: ColumnaAmsesaKey;
  label: string;
  excelHeader: string;
  porDefecto: boolean;
  soloIdSocio?: boolean;
}

export const COLUMNAS_AMSESA_EXPORT: DefinicionColumnaAmsesa[] = [
  { key: 'id_persona', label: 'IdPersona (obligatoria/default)', excelHeader: 'IdPersona', porDefecto: true },
  { key: 'documento_nro', label: 'documento_nro', excelHeader: 'documento_nro', porDefecto: false },
  { key: 'idsocio', label: 'idsocio', excelHeader: 'idsocio', porDefecto: false, soloIdSocio: true },
  { key: 'apellido', label: 'Apellido', excelHeader: 'apellido', porDefecto: false },
  { key: 'nombre', label: 'Nombre', excelHeader: 'nombre', porDefecto: false },
  { key: 'cuil', label: 'CUIL', excelHeader: 'cuil', porDefecto: false },
  { key: 'fechaalta', label: 'Fecha alta', excelHeader: 'fechaalta', porDefecto: false },
  { key: 'fechabaja', label: 'Fecha baja', excelHeader: 'fechabaja', porDefecto: false },
  { key: 'idestadopersona', label: 'Estado persona', excelHeader: 'idestadopersona', porDefecto: false },
  { key: 'fechanacimiento', label: 'Fecha nacimiento', excelHeader: 'fechanacimiento', porDefecto: false },
  { key: 'mail', label: 'Mail', excelHeader: 'mail', porDefecto: false },
  { key: 'telefono_nro', label: 'Teléfono', excelHeader: 'telefono_nro', porDefecto: false },
  { key: 'valor_buscado', label: 'Valor buscado (Excel)', excelHeader: 'valor_buscado', porDefecto: false },
];

export function construirTablaExcelAmsesaPersonas(
  filas: AmsesaPersonaItem[],
  columnasSeleccionadas: ColumnaAmsesaKey[],
  titulo = 'Personas Amsesa'
): TablaReporte {
  const defs = COLUMNAS_AMSESA_EXPORT.filter((c) => columnasSeleccionadas.includes(c.key));
  const activas = defs.length > 0 ? defs : [COLUMNAS_AMSESA_EXPORT[0]];

  return {
    titulo,
    columnas: activas.map((c) => ({
      key: c.key,
      titulo: c.excelHeader,
      tipo: c.key === 'id_persona' || c.key === 'idsocio' || c.key === 'idestadopersona' ? 'numero' : undefined,
    })),
    filas: filas.map((item) => {
      const registro: Record<string, string | number | null> = {};
      for (const col of activas) {
        registro[col.key] = item[col.key] ?? '';
      }
      return registro;
    }),
  };
}

export function construirTablaExcelAmsesaNoEncontrados(
  filas: AmsesaNoEncontradoItem[],
  modo: ModoBusquedaAmsesa
): TablaReporte {
  const headerClave = modo === 'idsocio' ? 'idsocio' : 'documento_nro';
  return {
    titulo: 'No encontrados',
    columnas: [
      { key: 'valor_buscado', titulo: headerClave },
      { key: 'motivo', titulo: 'motivo' },
    ],
    filas: filas.map((item) => ({
      valor_buscado: item.valor_buscado,
      motivo: item.motivo,
    })),
  };
}
