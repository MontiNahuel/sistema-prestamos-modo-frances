import { useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { apiClient } from '../../services/api/client';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import { hoyArgentina } from '../reportes/reportes';
import type { Columna, Valor } from '../reportes/reportes';

const POR_PAGINA = 50;
const TIPOS_IMPAGO = { 2: 'Impago de ente', 4: 'Impago manual' } as const;
const COLUMNAS: Columna[] = [
  { key: 'idprestador', titulo: 'ID prestador', tipo: 'numero' },
  { key: 'nro_prestamo', titulo: 'N.º préstamo', tipo: 'numero' },
  { key: 'nro_cuota', titulo: 'N.º cuota', tipo: 'numero' },
  { key: 'periodo_haber', titulo: 'Período haber de la cuota' },
  { key: 'importe', titulo: 'Importe', tipo: 'pesos' },
  { key: 'dni', titulo: 'DNI' },
  { key: 'fecha_movimiento', titulo: 'Fecha de movimiento', tipo: 'fecha-hora' },
  { key: 'tipo_impago', titulo: 'Tipo de impago' },
];

interface Impago {
  idprestador: number;
  nro_prestamo: number;
  nro_cuota: number;
  periodo_haber: string | null;
  importe: number | null;
  dni: string | null;
  fecha_movimiento: string;
  tipo_impago: keyof typeof TIPOS_IMPAGO;
}

interface Resultado {
  desde: string;
  hasta: string;
  filas: Record<string, Valor>[];
}

/** Formatea los valores que se muestran en pantalla. */
function mostrarValor(valor: Valor, columna: Columna): string {
  if (valor === null) return '—';
  if (columna.tipo === 'pesos') return formatPesos(Number(valor));
  if (columna.tipo === 'fecha-hora') {
    const [fecha, hora] = String(valor).split('T');
    return `${fecha.split('-').reverse().join('/')} ${hora.slice(0, 8)}`;
  }
  return String(valor);
}

/** Consulta el listado de Oracle y exporta todas las filas de la búsqueda actual. */
export function ImpagosView({ selectorReporte }: { selectorReporte: ReactNode }) {
  const [hoy] = useState(hoyArgentina);
  const [resultado, setResultado] = useState<Resultado | null>(null);
  const [cargando, setCargando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pagina, setPagina] = useState(1);
  const total = resultado?.filas.length ?? 0;
  const paginas = Math.max(1, Math.ceil(total / POR_PAGINA));

  const consultar = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const datos = new FormData(event.currentTarget);
    const desde = String(datos.get('fecha_desde'));
    const hasta = String(datos.get('fecha_hasta'));
    const periodo = String(datos.get('periodo_haber'));
    setResultado(null);
    if (desde > hasta) {
      setError('La fecha desde debe ser anterior o igual a la fecha hasta.');
      return;
    }
    setCargando(true);
    setError(null);
    setPagina(1);
    try {
      const impagos = await apiClient<Impago[]>('/api/v1/reportes-extra/impagos', {
        method: 'POST',
        body: JSON.stringify({
          fecha_desde: desde,
          fecha_hasta: hasta,
          periodo_haber: periodo.replace('-', '') || null,
          dni: datos.get('dni') ? Number(datos.get('dni')) : null,
          idprestador: datos.get('idprestador') ? Number(datos.get('idprestador')) : null,
          nro_prestamo: datos.get('nro_prestamo') ? Number(datos.get('nro_prestamo')) : null,
          tipo_impago: datos.get('tipo_impago') ? Number(datos.get('tipo_impago')) : null,
        }),
      });
      const filas = impagos.map((fila) => ({
        ...fila,
        tipo_impago: TIPOS_IMPAGO[fila.tipo_impago],
      }));
      setResultado({ desde, hasta, filas });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo consultar el listado de impagos.');
    } finally {
      setCargando(false);
    }
  };

  const exportar = async () => {
    if (!resultado?.filas.length) return;
    setExportando(true);
    setError(null);
    try {
      const { default: ExcelJS } = await import('exceljs');
      const libro = new ExcelJS.Workbook();
      agregarTablaExcel(libro, 'Impagos', {
        titulo: 'Impagos',
        columnas: COLUMNAS,
        filas: resultado.filas,
      });
      await descargarLibroExcel(libro, `impagos_${resultado.desde}_${resultado.hasta}.xlsx`);
    } catch {
      setError('No se pudo generar el archivo Excel de impagos.');
    } finally {
      setExportando(false);
    }
  };

  return (
    <>
      <form className="reportes-filtros" onSubmit={consultar} aria-label="Filtros de impagos">
        {selectorReporte}
        <label>
          Fecha de movimiento desde
          <input type="date" name="fecha_desde" defaultValue={`${hoy.slice(0, 7)}-01`} required />
        </label>
        <label>
          Fecha de movimiento hasta
          <input type="date" name="fecha_hasta" defaultValue={hoy} required />
        </label>
        <label>
          Período haber de la cuota
          <input type="month" name="periodo_haber" />
        </label>
        <label>
          DNI
          <input name="dni" inputMode="numeric" pattern="0*[1-9][0-9]*" maxLength={8} />
        </label>
        <label>
          ID prestador
          <input name="idprestador" type="number" min={1} max={Number.MAX_SAFE_INTEGER} />
        </label>
        <label>
          N.º préstamo
          <input name="nro_prestamo" type="number" min={1} max={Number.MAX_SAFE_INTEGER} />
        </label>
        <label>
          Tipo de impago
          <select name="tipo_impago">
            <option value="">Todos</option>
            <option value="2">{TIPOS_IMPAGO[2]}</option>
            <option value="4">{TIPOS_IMPAGO[4]}</option>
          </select>
        </label>
        <div className="flex items-end gap-2">
          <button type="submit" className="reportes-primario" disabled={cargando || exportando}>
            {cargando ? 'Buscando...' : 'Buscar'}
          </button>
          <button type="button" className="reportes-excel" disabled={!total || cargando || exportando}
            onClick={() => void exportar()}>
            {exportando ? 'Exportando...' : 'Excel'}
          </button>
        </div>
      </form>

      {error && <div className="reportes-error" role="alert">{error}</div>}
      {cargando && <div className="reportes-vacio" role="status">Consultando impagos en Oracle...</div>}
      {resultado && !total && (
        <div className="reportes-vacio" role="status">No hay impagos para los filtros seleccionados.</div>
      )}
      {resultado && total > 0 && (
        <div className="reportes-resultado">
          <div className="reportes-barra">
            <div>
              <h3>Listado de impagos</h3>
              <p role="status">{total.toLocaleString('es-AR')} registros</p>
            </div>
          </div>
          <div className="reportes-tabla" tabIndex={0} aria-label="Resultados de impagos">
            <table>
              <thead>
                <tr>{COLUMNAS.map((columna) => <th key={columna.key} scope="col">{columna.titulo}</th>)}</tr>
              </thead>
              <tbody>
                {resultado.filas.slice((pagina - 1) * POR_PAGINA, pagina * POR_PAGINA).map((fila, i) => (
                  <tr key={(pagina - 1) * POR_PAGINA + i}>
                    {COLUMNAS.map((columna) => (
                      <td key={columna.key} className={columna.tipo === 'pesos' ? 'reportes-numerico' : undefined}>
                        {mostrarValor(fila[columna.key], columna)}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {paginas > 1 && (
            <div className="reportes-paginacion">
              <span>Página {pagina} de {paginas}</span>
              <div>
                <button type="button" disabled={pagina === 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
                <button type="button" disabled={pagina === paginas} onClick={() => setPagina(pagina + 1)}>Siguiente</button>
              </div>
            </div>
          )}
        </div>
      )}
    </>
  );
}
