import type { CatalinasExcelFilaInput } from './catalinasConciliacion';

export interface LoteExcelCargado {
  id: string;
  archivo: string;
  huella: string;
  cargadoEn: string;
  cantidadFilas: number;
  importeTotal: number;
  fechasDetectadas: string[];
  filas: CatalinasExcelFilaInput[];
}

export const STORAGE_KEY_SIMULADOR_CATALINAS = 'coopya_reportes_extra_catalinas_simulador_v1';

const DNI_RE = /^\d{6,10}$/;

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

/** Convierte fechas de Excel (Date, serial numérico, YYYY-MM-DD o DD/MM/YYYY) a YYYY-MM-DD. */
export function normalizarFechaExcel(raw: unknown): string | null {
  if (raw === null || raw === undefined) return null;

  if (raw instanceof Date && !Number.isNaN(raw.getTime())) {
    return `${raw.getUTCFullYear()}-${pad2(raw.getUTCMonth() + 1)}-${pad2(raw.getUTCDate())}`;
  }

  if (typeof raw === 'number' && Number.isFinite(raw) && raw >= 36526 && raw <= 73050) {
    const baseMs = Date.UTC(1899, 11, 30);
    const fecha = new Date(baseMs + Math.round(raw) * 86400000);
    return `${fecha.getUTCFullYear()}-${pad2(fecha.getUTCMonth() + 1)}-${pad2(fecha.getUTCDate())}`;
  }

  const texto = String(raw).trim();
  if (!texto) return null;

  if (/^\d{4}-\d{2}-\d{2}/.test(texto)) {
    return texto.slice(0, 10);
  }

  const dmy4 = /^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/.exec(texto);
  if (dmy4) {
    return `${dmy4[3]}-${pad2(Number(dmy4[2]))}-${pad2(Number(dmy4[1]))}`;
  }

  const dmy2 = /^(\d{1,2})[/-](\d{1,2})[/-](\d{2})$/.exec(texto);
  if (dmy2) {
    return `20${dmy2[3]}-${pad2(Number(dmy2[2]))}-${pad2(Number(dmy2[1]))}`;
  }

  if (/^\d{5}$/.test(texto)) {
    const serialTexto = Number(texto);
    if (serialTexto >= 36526 && serialTexto <= 73050) {
      return normalizarFechaExcel(serialTexto);
    }
  }

  return null;
}

/** Convierte importes numéricos o textos con formato AR/EN a número redondeado a 2 decimales. */
export function normalizarImporteExcel(raw: unknown): number | null {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === 'number') {
    if (!Number.isFinite(raw) || raw <= 0) return null;
    return Math.round(raw * 100) / 100;
  }

  let texto = String(raw).trim().replace(/\$/g, '').replace(/\s+/g, '');
  if (!texto) return null;

  if (texto.includes(',') && texto.includes('.')) {
    if (texto.lastIndexOf(',') > texto.lastIndexOf('.')) {
      texto = texto.replace(/\./g, '').replace(',', '.');
    } else {
      texto = texto.replace(/,/g, '');
    }
  } else if (texto.includes(',')) {
    texto = texto.replace(',', '.');
  }

  const num = Number(texto);
  if (!Number.isFinite(num) || num <= 0) return null;
  return Math.round(num * 100) / 100;
}

function extraerValorCelda(raw: unknown): unknown {
  if (raw && typeof raw === 'object' && !(raw instanceof Date)) {
    const obj = raw as { result?: unknown; text?: unknown; richText?: Array<{ text: string }> };
    if (obj.result !== undefined) return obj.result;
    if (typeof obj.text === 'string') return obj.text;
    if (Array.isArray(obj.richText)) return obj.richText.map((item) => item.text).join('');
  }
  return raw;
}

function extraerDniValido(raw: unknown): string | null {
  if (raw === null || raw === undefined || raw instanceof Date) return null;
  if (typeof raw === 'number') {
    if (!Number.isFinite(raw) || !Number.isInteger(raw)) return null;
    if (raw < 1000000 || raw > 999999999) return null;
    return String(raw);
  }
  const limpio = String(raw).trim().replace(/\./g, '');
  if (!DNI_RE.test(limpio)) return null;
  const num = Number(limpio);
  if (!Number.isFinite(num) || num < 1000000 || num > 999999999) return null;
  return limpio;
}

function esNombrePersona(raw: unknown): boolean {
  if (typeof raw !== 'string') return false;
  const texto = raw.trim();
  if (texto.length < 4) return false;
  const upper = texto.toUpperCase();
  if (upper === 'TOTAL' || upper.includes('CATALINA') || upper === 'NOMBRE' || upper === 'APELLIDO') {
    return false;
  }
  return /[A-ZÁÉÍÓÚÑ?]{2,}/i.test(texto) && !/^\d+$/.test(texto);
}

interface MapaColumnasDetectado {
  colDni: number;
  colNombre: number;
  colImporte: number;
  colFecha: number;
  colPrestador: number | null;
}

/**
 * Detecta automáticamente las columnas (DNI, Nombre, Importe, Fecha, Prestador)
 * soportando archivos sin encabezado, con fila 1 vacía o con columnas extra desplazadas.
 */
function detectarColumnasRendicion(matriz: unknown[][]): MapaColumnasDetectado | null {
  const maxCols = matriz.reduce((acc, row) => Math.max(acc, row.length), 0);
  if (maxCols < 4) return null;

  const muestra = matriz.slice(0, Math.min(matriz.length, 80));

  // 1. Detectar columna de DNI (la columna con mayor cantidad de DNIs de 7-9 dígitos)
  const cuentaDni = new Array<number>(maxCols).fill(0);
  for (const row of muestra) {
    for (let c = 0; c < maxCols; c += 1) {
      if (extraerDniValido(extraerValorCelda(row[c])) !== null) {
        cuentaDni[c] += 1;
      }
    }
  }
  let colDni = -1;
  let maxDni = 0;
  for (let c = 0; c < maxCols; c += 1) {
    if (cuentaDni[c] > maxDni) {
      maxDni = cuentaDni[c];
      colDni = c;
    }
  }
  if (colDni < 0 || maxDni === 0) return null;

  // Filtrar filas que realmente tienen DNI en colDni para detectar el resto de columnas con precisión
  const filasConDni = muestra.filter(
    (row) => extraerDniValido(extraerValorCelda(row[colDni])) !== null
  );

  // 2. Detectar columna de Nombre (texto con nombres después de colDni)
  let colNombre = -1;
  let maxNombre = 0;
  for (let c = colDni + 1; c < maxCols; c += 1) {
    let hits = 0;
    for (const row of filasConDni) {
      if (esNombrePersona(extraerValorCelda(row[c]))) hits += 1;
    }
    if (hits > maxNombre) {
      maxNombre = hits;
      colNombre = c;
    }
  }

  // 3. Detectar columna de Importe (inmediatamente tras Nombre si existe, o numérica >0 tras DNI)
  let colImporte = -1;
  if (colNombre >= 0 && colNombre + 1 < maxCols) {
    let hitsImporte = 0;
    for (const row of filasConDni) {
      if (normalizarImporteExcel(extraerValorCelda(row[colNombre + 1])) !== null) {
        hitsImporte += 1;
      }
    }
    if (hitsImporte >= Math.max(1, Math.floor(filasConDni.length * 0.5))) {
      colImporte = colNombre + 1;
    }
  }
  if (colImporte < 0) {
    const inicioBusq = colNombre >= 0 ? colNombre + 1 : colDni + 1;
    let mejorScore = -1;
    for (let c = inicioBusq; c < maxCols; c += 1) {
      let validos = 0;
      let conDecimales = 0;
      let fechas = 0;
      for (const row of filasConDni) {
        const val = extraerValorCelda(row[c]);
        if (normalizarFechaExcel(val) !== null) fechas += 1;
        const imp = normalizarImporteExcel(val);
        if (imp !== null) {
          validos += 1;
          if (!Number.isInteger(imp)) conDecimales += 1;
        }
      }
      if (validos === 0 || fechas > validos * 0.8) continue;
      const score = validos + conDecimales * 2;
      if (score > mejorScore) {
        mejorScore = score;
        colImporte = c;
      }
    }
  }
  if (colImporte < 0) return null;

  // 4. Detectar columna de Fecha (primera columna tras Importe con fechas válidas)
  let colFecha = -1;
  let maxFechas = 0;
  for (let c = colImporte + 1; c < maxCols; c += 1) {
    let hits = 0;
    for (const row of filasConDni) {
      if (normalizarFechaExcel(extraerValorCelda(row[c])) !== null) hits += 1;
    }
    if (hits > maxFechas) {
      maxFechas = hits;
      colFecha = c;
    }
  }
  if (colFecha < 0 || maxFechas === 0) return null;

  // 5. Detectar columna opcional de Prestador (texto tras Fecha)
  let colPrestador: number | null = null;
  for (let c = colFecha + 1; c < maxCols; c += 1) {
    let hits = 0;
    for (const row of filasConDni) {
      const val = extraerValorCelda(row[c]);
      if (typeof val === 'string' && val.trim().length >= 3) hits += 1;
    }
    if (hits >= Math.max(1, Math.floor(filasConDni.length * 0.3))) {
      colPrestador = c;
    }
  }

  return { colDni, colNombre, colImporte, colFecha, colPrestador };
}

function calcularHuellaLote(filas: CatalinasExcelFilaInput[]): string {
  let acc = 2166136261;
  for (const fila of filas) {
    const token = `${fila.dni}|${fila.importe.toFixed(2)}|${fila.fecha}|${fila.fila_excel}`;
    for (let i = 0; i < token.length; i += 1) {
      acc ^= token.charCodeAt(i);
      acc = Math.imul(acc, 16777619);
    }
  }
  return `${filas.length}_${(acc >>> 0).toString(16)}`;
}

/**
 * Parsea filas tabulares (sin deduplicar nunca) detectando automáticamente la ubicación
 * de DNI, Nombre, Importe, Fecha y Prestador, saltando encabezados, vacías y fila TOTAL.
 */
export function parsearFilasRendicionCatalinas(
  matriz: unknown[][],
  nombreArchivo: string
): { lote?: LoteExcelCargado; filasOmitidas: number; error?: string } {
  const mapa = detectarColumnasRendicion(matriz);
  if (!mapa) {
    return {
      filasOmitidas: matriz.length,
      error: `No se pudieron identificar columnas de DNI, Importe y Fecha en "${nombreArchivo}".`,
    };
  }

  const filas: CatalinasExcelFilaInput[] = [];
  let filasOmitidas = 0;

  for (let i = 0; i < matriz.length; i += 1) {
    const row = matriz[i] ?? [];
    const dniRaw = extraerDniValido(extraerValorCelda(row[mapa.colDni]));
    if (!dniRaw) {
      if (row.some((v) => v !== null && v !== undefined && String(v).trim() !== '')) {
        filasOmitidas += 1;
      }
      continue;
    }

    const importe = normalizarImporteExcel(extraerValorCelda(row[mapa.colImporte]));
    const fecha = normalizarFechaExcel(extraerValorCelda(row[mapa.colFecha]));
    if (importe === null || !fecha) {
      filasOmitidas += 1;
      continue;
    }

    const nombreVal = mapa.colNombre >= 0 ? extraerValorCelda(row[mapa.colNombre]) : null;
    const prestadorVal =
      mapa.colPrestador !== null ? extraerValorCelda(row[mapa.colPrestador]) : null;
    const nombre = nombreVal !== null && nombreVal !== undefined ? String(nombreVal).trim() || null : null;
    const prestador =
      prestadorVal !== null && prestadorVal !== undefined
        ? String(prestadorVal).trim() || null
        : 'CATALINAS CAPITAL M.';

    filas.push({
      archivo: nombreArchivo,
      fila_excel: i + 1,
      dni: dniRaw,
      nombre,
      importe,
      fecha,
      prestador,
    });
  }

  if (filas.length === 0) {
    return {
      filasOmitidas,
      error: `No se encontraron filas válidas en "${nombreArchivo}".`,
    };
  }

  const importeTotal = Math.round(filas.reduce((acc, f) => acc + f.importe, 0) * 100) / 100;
  const fechasDetectadas = Array.from(new Set(filas.map((f) => f.fecha))).sort();
  const huella = calcularHuellaLote(filas);

  return {
    filasOmitidas,
    lote: {
      id: `${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
      archivo: nombreArchivo,
      huella,
      cargadoEn: new Date().toISOString(),
      cantidadFilas: filas.length,
      importeTotal,
      fechasDetectadas,
      filas,
    },
  };
}

function parsearLineaCsv(linea: string, delimitador: string): string[] {
  const resultado: string[] = [];
  let actual = '';
  let enComillas = false;
  for (let i = 0; i < linea.length; i += 1) {
    const ch = linea[i];
    if (ch === '"') {
      if (enComillas && linea[i + 1] === '"') {
        actual += '"';
        i += 1;
      } else {
        enComillas = !enComillas;
      }
    } else if (ch === delimitador && !enComillas) {
      resultado.push(actual.trim());
      actual = '';
    } else {
      actual += ch;
    }
  }
  resultado.push(actual.trim());
  return resultado;
}

/** Parsea texto CSV (detectando coma o punto y coma) a un LoteExcelCargado. */
export function parsearCsvRendicionCatalinas(
  contenido: string,
  nombreArchivo: string
): { lote?: LoteExcelCargado; filasOmitidas: number; error?: string } {
  const lineas = contenido.replace(/^\uFEFF/, '').split(/\r?\n/);
  const primeraNoVacia = lineas.find((l) => l.trim().length > 0) ?? '';
  const cantPuntoComa = (primeraNoVacia.match(/;/g) ?? []).length;
  const cantComa = (primeraNoVacia.match(/,/g) ?? []).length;
  const delimitador = cantPuntoComa > cantComa ? ';' : ',';
  const matriz = lineas.map((linea) => parsearLineaCsv(linea, delimitador));
  return parsearFilasRendicionCatalinas(matriz, nombreArchivo);
}

/** Lee un archivo .xlsx o .csv desde el navegador sin subir binarios al backend. */
export async function leerArchivoRendicionCatalinas(
  file: File
): Promise<{ lote?: LoteExcelCargado; filasOmitidas: number; error?: string }> {
  const nombre = file.name;
  const lower = nombre.toLowerCase();

  if (lower.endsWith('.csv') || lower.endsWith('.txt')) {
    const texto = await file.text();
    return parsearCsvRendicionCatalinas(texto, nombre);
  }

  if (lower.endsWith('.xlsx')) {
    const ExcelJS = (await import('exceljs')).default;
    const workbook = new ExcelJS.Workbook();
    const buffer = await file.arrayBuffer();
    await workbook.xlsx.load(buffer);
    if (workbook.worksheets.length === 0) {
      return { filasOmitidas: 0, error: `El archivo "${nombre}" no contiene hojas.` };
    }

    let ultimoError: string | undefined;
    for (const worksheet of workbook.worksheets) {
      const maxRow = worksheet.rowCount;
      const maxCol = Math.max(worksheet.columnCount, 12);
      if (maxRow === 0) continue;

      const matriz: unknown[][] = [];
      for (let r = 1; r <= maxRow; r += 1) {
        const row = worksheet.getRow(r);
        const valores: unknown[] = [];
        for (let c = 1; c <= maxCol; c += 1) {
          valores.push(row.getCell(c).value);
        }
        matriz.push(valores);
      }

      const resultado = parsearFilasRendicionCatalinas(matriz, nombre);
      if (resultado.lote) return resultado;
      ultimoError = resultado.error;
    }

    return {
      filasOmitidas: 0,
      error:
        ultimoError ??
        `No se encontraron filas válidas en ninguna hoja de "${nombre}".`,
    };
  }

  return {
    filasOmitidas: 0,
    error: `Formato no soportado para "${nombre}". Suba archivos .xlsx o .csv.`,
  };
}

export function cargarLotesExcelGuardados(): LoteExcelCargado[] {
  if (typeof window === 'undefined' || !window.localStorage) return [];
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY_SIMULADOR_CATALINAS);
    if (!raw) return [];
    const parsed: unknown = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (item): item is LoteExcelCargado =>
        Boolean(item) &&
        typeof item === 'object' &&
        typeof (item as LoteExcelCargado).archivo === 'string' &&
        Array.isArray((item as LoteExcelCargado).filas)
    );
  } catch {
    return [];
  }
}

export function guardarLotesExcel(lotes: LoteExcelCargado[]): { ok: boolean; error?: string } {
  if (typeof window === 'undefined' || !window.localStorage) return { ok: true };
  try {
    if (lotes.length === 0) {
      window.localStorage.removeItem(STORAGE_KEY_SIMULADOR_CATALINAS);
    } else {
      window.localStorage.setItem(STORAGE_KEY_SIMULADOR_CATALINAS, JSON.stringify(lotes));
    }
    return { ok: true };
  } catch {
    return {
      ok: false,
      error:
        'No se pudo guardar en localStorage (espacio insuficiente). La simulación sigue activa en memoria.',
    };
  }
}
