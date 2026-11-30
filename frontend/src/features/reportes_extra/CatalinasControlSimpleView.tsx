import { useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError } from '../../services/api/client';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import {
  claseBadgeEstadoControlSimple,
  construirCsvImputacionCatalinas,
  construirTablaExcelControlSimple,
  descargarCsvTexto,
  etiquetaEstadoControlSimple,
  filtrarFilasCsvImputacion,
} from './catalinasControlSimple';
import type {
  CatalinasControlSimpleFilaResult,
  CatalinasControlSimpleResponse,
  EstadoControlSimple,
  SubestadoNoCobrado,
} from './catalinasControlSimple';
import { leerArchivoRendicionCatalinas } from './catalinasExcelParser';
import type { LoteExcelCargado } from './catalinasExcelParser';
import { normalizarPeriodoAAAAMM } from './reportesExtra';
import { controlarExcelSimpleCatalinas } from './reportesExtraApi';

const POR_PAGINA = 50;

type FiltroEstadoSimple =
  | 'todos'
  | EstadoControlSimple
  | 'COBRADO_OTRO_PERIODO'
  | SubestadoNoCobrado;

function formatearPeriodo(periodo: string): string {
  return periodo.length === 6 ? `${periodo.slice(0, 4)}-${periodo.slice(4, 6)}` : periodo;
}

function formatearFechaCorta(fechaIso: string | null): string {
  if (!fechaIso) return '';
  const partes = fechaIso.split('-');
  return partes.length === 3 ? `${partes[2]}/${partes[1]}/${partes[0]}` : fechaIso;
}

interface CatalinasControlSimpleViewProps {
  selectorReporte?: ReactNode;
}

export function CatalinasControlSimpleView({ selectorReporte }: CatalinasControlSimpleViewProps) {
  const inputFileRef = useRef<HTMLInputElement | null>(null);
  const [lote, setLote] = useState<LoteExcelCargado | null>(null);
  const [periodoOverride, setPeriodoOverride] = useState('');
  const [haberEstricto, setHaberEstricto] = useState(false);
  const [usarMargenFlexible, setUsarMargenFlexible] = useState(false);
  const [toleranciaPorcentaje, setToleranciaPorcentaje] = useState('5');
  const [respuesta, setRespuesta] = useState<CatalinasControlSimpleResponse | null>(null);
  const [filtroEstado, setFiltroEstado] = useState<FiltroEstadoSimple>('todos');
  const [busqueda, setBusqueda] = useState('');
  const [pagina, setPagina] = useState(1);
  const [leyendo, setLeyendo] = useState(false);
  const [consultando, setConsultando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const manejarArchivo = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setLeyendo(true);
    setError(null);
    setRespuesta(null);
    setPagina(1);
    try {
      const parsed = await leerArchivoRendicionCatalinas(file);
      if (parsed.error || !parsed.lote) {
        setLote(null);
        setError(parsed.error ?? `No se pudo leer "${file.name}".`);
        return;
      }
      setLote(parsed.lote);
    } catch (err) {
      setLote(null);
      setError(err instanceof Error ? err.message : 'Error leyendo el archivo Excel.');
    } finally {
      setLeyendo(false);
      if (inputFileRef.current) inputFileRef.current.value = '';
    }
  };

  const ejecutarControl = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (!lote) {
      setError('Seleccione un archivo Excel (.xlsx) o CSV de rendición.');
      return;
    }

    let periodoNormalizado: string | null = null;
    if (periodoOverride.trim()) {
      periodoNormalizado = normalizarPeriodoAAAAMM(periodoOverride);
      if (!periodoNormalizado) {
        setError('El período de lote Oracle es inválido.');
        return;
      }
    }

    let toleranciaPct = 0;
    if (usarMargenFlexible) {
      const num = Number(toleranciaPorcentaje.replace(',', '.'));
      if (!Number.isFinite(num) || num < 0 || num > 100) {
        setError('El margen flexible debe ser un porcentaje entre 0 y 100.');
        return;
      }
      toleranciaPct = Number((num / 100).toFixed(4));
    }

    setConsultando(true);
    setError(null);
    setFiltroEstado('todos');
    setPagina(1);
    try {
      const data = await controlarExcelSimpleCatalinas({
        filas: lote.filas,
        periodo_oracle_override: periodoNormalizado,
        haber_estricto: haberEstricto,
        usar_margen_flexible: usarMargenFlexible,
        tolerancia_pct: toleranciaPct,
      });
      setRespuesta(data);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : 'No se pudo controlar el Excel contra Oracle.'
      );
    } finally {
      setConsultando(false);
    }
  };

  const filasFiltradas = useMemo<CatalinasControlSimpleFilaResult[]>(() => {
    if (!respuesta) return [];
    const term = busqueda.trim().toLowerCase();
    return respuesta.filas.filter((f) => {
      if (filtroEstado === 'COBRADO_OTRO_PERIODO') {
        if (!(f.estado === 'COBRADO' && f.cobrado_en_otro_periodo)) return false;
      } else if (
        filtroEstado === 'IMPORTE_EXACTO' ||
        filtroEstado === 'DENTRO_FLEXIBLE' ||
        filtroEstado === 'ATENCION'
      ) {
        if (f.subestado_flexible !== filtroEstado) return false;
      } else if (filtroEstado !== 'todos' && f.estado !== filtroEstado) {
        return false;
      }
      if (!term) return true;
      return (
        f.dni.includes(term) ||
        (f.nombre ?? '').toLowerCase().includes(term) ||
        String(f.idprestamo ?? '').includes(term) ||
        String(f.idcobro ?? '').includes(term) ||
        (f.periodo_haber_lote ?? '').includes(term) ||
        f.detalle_oracle.toLowerCase().includes(term)
      );
    });
  }, [respuesta, filtroEstado, busqueda]);

  const totalPaginas = Math.max(1, Math.ceil(filasFiltradas.length / POR_PAGINA));
  const paginaActual = Math.min(pagina, totalPaginas);
  const inicio = (paginaActual - 1) * POR_PAGINA;

  const filasCsvImputacion = useMemo(
    () => (respuesta?.usar_margen_flexible ? filtrarFilasCsvImputacion(filasFiltradas) : []),
    [respuesta, filasFiltradas]
  );

  const exportarCsvImputacion = () => {
    if (!respuesta || !respuesta.usar_margen_flexible || filasCsvImputacion.length === 0) return;
    const csv = construirCsvImputacionCatalinas(filasCsvImputacion, 68);
    if (!csv) return;
    const base = respuesta.resumen.archivo.replace(/\.(xlsx|csv|txt)$/i, '') || 'rendicion';
    descargarCsvTexto(csv, `imputacion_catalinas_${base}.csv`);
  };

  const exportarExcel = async () => {
    if (!respuesta) return;
    setExportando(true);
    try {
      const ExcelJS = (await import('exceljs')).default;
      const libro = new ExcelJS.Workbook();
      agregarTablaExcel(
        libro,
        'Control Simple',
        construirTablaExcelControlSimple(filasFiltradas)
      );
      const base = respuesta.resumen.archivo.replace(/\.(xlsx|csv|txt)$/i, '') || 'rendicion';
      await descargarLibroExcel(libro, `control_simple_${base}.xlsx`);
    } catch (err) {
      setError(
        err instanceof Error ? `No se pudo generar el Excel: ${err.message}` : 'Error al exportar.'
      );
    } finally {
      setExportando(false);
    }
  };

  return (
    <>
      <form className="reportes-filtros" onSubmit={(e) => void ejecutarControl(e)}>
        {selectorReporte}

        <label className="reportes-buscar">
          Archivo Excel (.xlsx) o CSV de rendición (1 archivo por vez)
          <input
            ref={inputFileRef}
            type="file"
            accept=".xlsx,.csv,.txt"
            disabled={leyendo || consultando}
            onChange={(e) => void manejarArchivo(e)}
          />
        </label>

        <label>
          Haber estricto
          <select
            aria-label="Haber estricto"
            value={haberEstricto ? 'S' : 'N'}
            onChange={(e) => setHaberEstricto(e.target.value === 'S')}
          >
            <option value="N">No (buscar también en posteriores)</option>
            <option value="S">Sí (solo el período indicado)</option>
          </select>
        </label>

        <label>
          Período haber base (opcional)
          <input
            type="month"
            value={periodoOverride}
            onChange={(e) => setPeriodoOverride(e.target.value)}
          />
        </label>

        <label className="flex flex-col justify-end gap-1">
          <span>Margen flexible</span>
          <span className="flex h-[38px] items-center gap-2 rounded-lg border border-slate-300 bg-white px-2.5 text-sm font-normal text-slate-700">
            <input
              type="checkbox"
              aria-label="Habilitar margen flexible"
              checked={usarMargenFlexible}
              onChange={(e) => setUsarMargenFlexible(e.target.checked)}
            />
            Aplicar tolerancia (%)
          </span>
        </label>

        {usarMargenFlexible && (
          <label>
            Porcentaje flexible (%)
            <input
              type="number"
              min="0"
              max="100"
              step="0.5"
              value={toleranciaPorcentaje}
              onChange={(e) => setToleranciaPorcentaje(e.target.value)}
            />
          </label>
        )}

        <div className="flex items-end gap-2">
          <button
            type="submit"
            className="reportes-primario flex-1"
            disabled={consultando || leyendo || !lote}
          >
            {consultando ? 'Consultando Oracle...' : 'Controlar Excel'}
          </button>
          <button
            type="button"
            className="reportes-excel"
            disabled={!respuesta || exportando}
            onClick={() => void exportarExcel()}
          >
            {exportando ? 'Exportando...' : 'Excel'}
          </button>
          <button
            type="button"
            className="reportes-excel"
            title="Descarga CSV sin cabecera (idprestador,prestamo,haber,importe) solo para filas No cobrado aplicables con Margen flexible activo"
            disabled={!respuesta?.usar_margen_flexible || filasCsvImputacion.length === 0}
            onClick={exportarCsvImputacion}
          >
            {filasCsvImputacion.length > 0 ? `CSV (${filasCsvImputacion.length})` : 'CSV'}
          </button>
        </div>
      </form>

      {lote && (
        <div className="mb-3 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-700">
          <strong>Archivo listo:</strong> {lote.archivo} ·{' '}
          {lote.cantidadFilas.toLocaleString('es-AR')} filas · Total{' '}
          <strong>{formatPesos(lote.importeTotal)}</strong> · Fecha(s):{' '}
          {lote.fechasDetectadas.join(', ')}
        </div>
      )}

      {error && <div className="reportes-error">{error}</div>}

      {!respuesta && !consultando && !error && (
        <div className="reportes-vacio">
          Seleccione un archivo Excel/CSV de rendición y presione <strong>Controlar Excel</strong>{' '}
          para verificar qué filas figuran como <strong>Cobrado</strong> y cuáles como{' '}
          <strong>No cobrado</strong>. Tilde <strong>Margen flexible</strong> para evaluar cuáles no
          cobrados entran en tolerancia (<em>Dentro del flexible</em>) y cuáles requieren análisis (
          <em>Atención</em>).
        </div>
      )}

      {consultando && (
        <div className="reportes-vacio">
          Verificando {lote?.cantidadFilas ?? 0} filas contra Oracle...
        </div>
      )}

      {respuesta && !consultando && (
        <>
          {respuesta.resumen.cobrados_otro_periodo > 0 && (
            <div className="mb-3 rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950">
              <strong>Atención — cobros imputados en otro período haber:</strong>{' '}
              {respuesta.resumen.cobrados_otro_periodo.toLocaleString('es-AR')} fila(s) por{' '}
              <strong>{formatPesos(respuesta.resumen.importe_cobrados_otro_periodo)}</strong> no
              figuraban aplicadas en el período del Excel pero sí aparecen aplicadas en período(s)
              posterior(es):{' '}
              <strong>
                {respuesta.periodos_posteriores_usados.map(formatearPeriodo).join(', ')}
              </strong>
              . En préstamos de cuota fija, verifique que no corresponda al pago propio de ese mes
              posterior o active <em>Haber estricto = Sí</em>.
            </div>
          )}

          {respuesta.haber_estricto && respuesta.periodos_sin_lote.length > 0 && (
            <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              No hay lote cargado en Oracle para el período{' '}
              <strong>{respuesta.periodos_sin_lote.map(formatearPeriodo).join(', ')}</strong>.
              Desactive <em>Haber estricto</em> para buscar automáticamente en períodos posteriores,
              o indique otro mes en <em>Período haber base (opcional)</em>.
            </div>
          )}

          <div className="reportes-resumen">
            <div>
              <span>Total Excel</span>
              <strong>{formatPesos(respuesta.resumen.total_importe_excel)}</strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.total_filas.toLocaleString('es-AR')} filas
                {respuesta.usar_margen_flexible
                  ? ` · Margen ${(respuesta.tolerancia_pct * 100).toFixed(1)}%`
                  : ''}
              </span>
            </div>
            <div>
              <span>Cobrado</span>
              <strong className="!text-[#166534]">
                {formatPesos(respuesta.resumen.importe_cobrados)}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.cobrados_otro_periodo > 0
                  ? `${respuesta.resumen.cobrados.toLocaleString('es-AR')} filas (${respuesta.resumen.cobrados_mismo_periodo} en período · ${respuesta.resumen.cobrados_otro_periodo} en posteriores)`
                  : `${respuesta.resumen.cobrados.toLocaleString('es-AR')} filas aplicadas`}
              </span>
            </div>
            <div>
              <span>No cobrado</span>
              <strong className="!text-[#991b1b]">
                {formatPesos(respuesta.resumen.importe_no_cobrados)}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.usar_margen_flexible
                  ? `${respuesta.resumen.no_cobrados.toLocaleString('es-AR')} filas (${respuesta.resumen.no_cobrados_importe_exacto} exacto · ${respuesta.resumen.no_cobrados_dentro_flexible} flexible · ${respuesta.resumen.no_cobrados_atencion} atención)`
                  : `${respuesta.resumen.no_cobrados.toLocaleString('es-AR')} filas sin aplicar`}
              </span>
            </div>
          </div>

          <div className="reportes-resultado">
            <div className="reportes-barra">
              <div className="text-sm text-slate-600">
                Mostrando {filasFiltradas.length.toLocaleString('es-AR')} de{' '}
                {respuesta.filas.length.toLocaleString('es-AR')} filas
                {respuesta.lotes_detectados.some((l) => l.idcobro !== null) && (
                  <>
                    {' · Lote(s) Oracle: '}
                    {respuesta.lotes_detectados
                      .filter((l) => l.idcobro !== null)
                      .map((l) =>
                        l.periodo_haber
                          ? `#${l.idcobro} (${formatearPeriodo(l.periodo_haber)})`
                          : `#${l.idcobro}`
                      )
                      .join(', ')}
                  </>
                )}
              </div>

              <div className="flex flex-wrap gap-2">
                <select
                  aria-label="Filtrar estado"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  value={filtroEstado}
                  onChange={(e) => {
                    setFiltroEstado(e.target.value as FiltroEstadoSimple);
                    setPagina(1);
                  }}
                >
                  <option value="todos">Todos los estados</option>
                  <option value="COBRADO">Cobrado (todos)</option>
                  <option value="COBRADO_OTRO_PERIODO">Cobrado (otro período)</option>
                  <option value="NO_COBRADO">No cobrado (todos)</option>
                  {respuesta.usar_margen_flexible && (
                    <>
                      <option value="IMPORTE_EXACTO">No cobrado (Importe exacto)</option>
                      <option value="DENTRO_FLEXIBLE">No cobrado (Dentro del flexible)</option>
                      <option value="ATENCION">No cobrado (Atención)</option>
                    </>
                  )}
                </select>

                <input
                  type="search"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  placeholder="Buscar DNI, persona, lote o error..."
                  value={busqueda}
                  onChange={(e) => {
                    setBusqueda(e.target.value);
                    setPagina(1);
                  }}
                />
              </div>
            </div>

            <div className="reportes-tabla" tabIndex={0} aria-label="Control Simple Catalinas">
              <table>
                <thead>
                  <tr>
                    <th>Fila</th>
                    <th>Fecha</th>
                    <th>DNI</th>
                    <th>Persona</th>
                    <th className="text-right">Importe</th>
                    <th>Estado</th>
                    <th>Lote / Haber</th>
                    <th>Préstamo</th>
                    <th>Cuota</th>
                    <th>Detalle / Error Oracle</th>
                  </tr>
                </thead>
                <tbody>
                  {filasFiltradas.slice(inicio, inicio + POR_PAGINA).map((f) => (
                    <tr key={`${f.fila_excel}-${f.dni}-${f.importe}`}>
                      <td>#{f.fila_excel}</td>
                      <td>{f.fecha}</td>
                      <td>{f.dni}</td>
                      <td>{f.nombre ?? '-'}</td>
                      <td className="text-right font-semibold">{formatPesos(f.importe)}</td>
                      <td>
                        <span
                          className={claseBadgeEstadoControlSimple(
                            f.estado,
                            f.cobrado_en_otro_periodo,
                            f.subestado_flexible
                          )}
                        >
                          {etiquetaEstadoControlSimple(
                            f.estado,
                            f.cobrado_en_otro_periodo,
                            f.subestado_flexible
                          )}
                        </span>
                      </td>
                      <td>
                        {f.idcobro ? `#${f.idcobro}` : '-'}
                        {f.periodo_haber_lote && (
                          <div
                            className={`text-xs ${
                              f.cobrado_en_otro_periodo
                                ? 'font-semibold text-amber-800'
                                : 'text-slate-500'
                            }`}
                          >
                            Haber {formatearPeriodo(f.periodo_haber_lote)}
                            {f.fecha_recepcion_lote
                              ? ` · ${formatearFechaCorta(f.fecha_recepcion_lote)}`
                              : ''}
                          </div>
                        )}
                      </td>
                      <td>
                        {f.idprestamo ? `#${f.idprestamo}` : '-'}
                        {f.cuota_periodo && (
                          <div className="text-xs text-slate-500">Cuota {f.cuota_periodo}</div>
                        )}
                      </td>
                      <td>{f.estado === 'COBRADO' && f.numero_cuota ? f.numero_cuota : '-'}</td>
                      <td className="text-xs">{f.detalle_oracle}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {totalPaginas > 1 && (
              <div className="reportes-paginacion">
                <button
                  type="button"
                  disabled={paginaActual <= 1}
                  onClick={() => setPagina((p) => Math.max(1, p - 1))}
                >
                  Anterior
                </button>
                <span>
                  Página {paginaActual} de {totalPaginas}
                </span>
                <button
                  type="button"
                  disabled={paginaActual >= totalPaginas}
                  onClick={() => setPagina((p) => Math.min(totalPaginas, p + 1))}
                >
                  Siguiente
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
