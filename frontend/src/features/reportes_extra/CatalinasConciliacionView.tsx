import { useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError } from '../../services/api/client';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import {
  claseBadgeCategoriaConciliacion,
  construirTablaExcelConciliacionFilas,
  construirTablaExcelPrestamosReconstruidos,
  etiquetaCategoriaConciliacion,
} from './catalinasConciliacion';
import type {
  CatalinasConciliacionFilaResult,
  CatalinasConciliacionResponse,
  CatalinasPrestamoReconstruido,
  CategoriaConciliacion,
} from './catalinasConciliacion';
import {
  cargarLotesExcelGuardados,
  guardarLotesExcel,
  leerArchivoRendicionCatalinas,
} from './catalinasExcelParser';
import type { LoteExcelCargado } from './catalinasExcelParser';
import type { UsarTolerancia } from './reportesExtra';
import { simularConciliacionCatalinas } from './reportesExtraApi';

const POR_PAGINA = 50;

type ModoTablaSimulador = 'filas' | 'prestamos';
type FiltroCategoria = 'todas' | CategoriaConciliacion;

interface CatalinasConciliacionViewProps {
  selectorReporte?: ReactNode;
}

export function CatalinasConciliacionView({ selectorReporte }: CatalinasConciliacionViewProps) {
  const inputFileRef = useRef<HTMLInputElement | null>(null);
  const [lotes, setLotes] = useState<LoteExcelCargado[]>(() => cargarLotesExcelGuardados());
  const [usarTolerancia, setUsarTolerancia] = useState<UsarTolerancia>('S');
  const [toleranciaPctTexto, setToleranciaPctTexto] = useState('5');
  const [respuesta, setRespuesta] = useState<CatalinasConciliacionResponse | null>(null);
  const [modoTabla, setModoTabla] = useState<ModoTablaSimulador>('filas');
  const [filtroCat, setFiltroCat] = useState<FiltroCategoria>('todas');
  const [busqueda, setBusqueda] = useState('');
  const [pagina, setPagina] = useState(1);
  const [leyendoArchivos, setLeyendoArchivos] = useState(false);
  const [simulando, setSimulando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const actualizarLotes = (updater: (prev: LoteExcelCargado[]) => LoteExcelCargado[]) => {
    setLotes((prev) => {
      const siguiente = updater(prev);
      const res = guardarLotesExcel(siguiente);
      if (!res.ok && res.error) setAviso(res.error);
      return siguiente;
    });
  };

  const totalFilasCargadas = useMemo(
    () => lotes.reduce((acc, lote) => acc + lote.cantidadFilas, 0),
    [lotes]
  );
  const totalImporteCargado = useMemo(
    () => Math.round(lotes.reduce((acc, lote) => acc + lote.importeTotal, 0) * 100) / 100,
    [lotes]
  );

  const manejarSeleccionArchivos = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(event.target.files ?? []);
    if (files.length === 0) return;

    setLeyendoArchivos(true);
    setError(null);
    setAviso(null);
    const nuevos: LoteExcelCargado[] = [];
    const mensajesAviso: string[] = [];
    const huellasExistentes = new Set(lotes.map((l) => l.huella));

    try {
      for (const file of files) {
        const parsed = await leerArchivoRendicionCatalinas(file);
        if (parsed.error || !parsed.lote) {
          mensajesAviso.push(parsed.error ?? `No se pudo leer "${file.name}".`);
          continue;
        }
        if (huellasExistentes.has(parsed.lote.huella)) {
          mensajesAviso.push(
            `"${file.name}" ya estaba cargado en la simulación (contenido idéntico); se omitió para no duplicar.`
          );
          continue;
        }
        huellasExistentes.add(parsed.lote.huella);
        nuevos.push(parsed.lote);
      }

      if (nuevos.length > 0) {
        actualizarLotes((prev) => [...prev, ...nuevos]);
        setRespuesta(null);
      }
      if (mensajesAviso.length > 0) {
        setAviso(mensajesAviso.join(' '));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error leyendo archivos Excel.');
    } finally {
      setLeyendoArchivos(false);
      if (inputFileRef.current) inputFileRef.current.value = '';
    }
  };

  const quitarLote = (id: string) => {
    actualizarLotes((prev) => prev.filter((item) => item.id !== id));
    setRespuesta(null);
  };

  const reiniciarSimulacion = () => {
    actualizarLotes(() => []);
    setRespuesta(null);
    setError(null);
    setAviso(null);
    setPagina(1);
  };

  const ejecutarSimulacion = async (event?: React.FormEvent) => {
    event?.preventDefault();
    if (lotes.length === 0) {
      setError('Suba al menos un archivo Excel o CSV de rendición Catalinas.');
      return;
    }

    let toleranciaPct = 0;
    if (usarTolerancia === 'S') {
      const parsed = Number(toleranciaPctTexto.replace(',', '.'));
      if (!Number.isFinite(parsed) || parsed < 0 || parsed > 100) {
        setError('La tolerancia debe ser un porcentaje entre 0 y 100.');
        return;
      }
      toleranciaPct = Number((parsed / 100).toFixed(4));
    }

    setSimulando(true);
    setError(null);
    setPagina(1);
    try {
      const filas = lotes.flatMap((lote) => lote.filas);
      const data = await simularConciliacionCatalinas({
        filas,
        tolerancia_pct: toleranciaPct,
        margen_dias_lote: 3,
      });
      setRespuesta(data);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : 'No se pudo ejecutar la simulación contra Oracle.'
      );
    } finally {
      setSimulando(false);
    }
  };

  const filasFiltradas = useMemo<CatalinasConciliacionFilaResult[]>(() => {
    if (!respuesta) return [];
    const term = busqueda.trim().toLowerCase();
    return respuesta.filas.filter((f) => {
      if (filtroCat !== 'todas' && f.categoria !== filtroCat) return false;
      if (!term) return true;
      return (
        f.dni.includes(term) ||
        (f.nombre ?? '').toLowerCase().includes(term) ||
        f.archivo.toLowerCase().includes(term) ||
        String(f.idprestamo ?? '').includes(term) ||
        f.estado_cobrodetalle.toLowerCase().includes(term) ||
        f.observacion.toLowerCase().includes(term)
      );
    });
  }, [respuesta, filtroCat, busqueda]);

  const prestamosFiltrados = useMemo<CatalinasPrestamoReconstruido[]>(() => {
    if (!respuesta) return [];
    const term = busqueda.trim().toLowerCase();
    return respuesta.prestamos_reconstruidos.filter((p) => {
      if (!term) return true;
      return (
        p.dni.includes(term) ||
        (p.nombre_persona ?? '').toLowerCase().includes(term) ||
        String(p.idprestamo).includes(term)
      );
    });
  }, [respuesta, busqueda]);

  const listaActiva = modoTabla === 'filas' ? filasFiltradas : prestamosFiltrados;
  const totalPaginas = Math.max(1, Math.ceil(listaActiva.length / POR_PAGINA));
  const paginaActual = Math.min(pagina, totalPaginas);
  const inicio = (paginaActual - 1) * POR_PAGINA;

  const exportarExcel = async () => {
    if (!respuesta) return;
    setExportando(true);
    try {
      const ExcelJS = (await import('exceljs')).default;
      const libro = new ExcelJS.Workbook();
      agregarTablaExcel(
        libro,
        'Detalle Conciliación',
        construirTablaExcelConciliacionFilas(filasFiltradas)
      );
      agregarTablaExcel(
        libro,
        'Resumen Préstamos',
        construirTablaExcelPrestamosReconstruidos(prestamosFiltrados)
      );
      await descargarLibroExcel(libro, 'conciliacion_simulador_catalinas.xlsx');
    } catch (err) {
      setError(err instanceof Error ? `No se pudo generar el Excel: ${err.message}` : 'Error al exportar.');
    } finally {
      setExportando(false);
    }
  };

  return (
    <>
      <form className="reportes-filtros" onSubmit={(e) => void ejecutarSimulacion(e)}>
        {selectorReporte}

        <label className="reportes-buscar">
          Agregar archivos Excel (.xlsx) o CSV de rendición
          <input
            ref={inputFileRef}
            type="file"
            accept=".xlsx,.csv,.txt"
            multiple
            disabled={leyendoArchivos || simulando}
            onChange={(e) => void manejarSeleccionArchivos(e)}
          />
        </label>

        <label>
          Usar tolerancia
          <select
            value={usarTolerancia}
            onChange={(e) => setUsarTolerancia(e.target.value as UsarTolerancia)}
          >
            <option value="N">No (importe exacto)</option>
            <option value="S">Sí (margen %)</option>
          </select>
        </label>

        {usarTolerancia === 'S' && (
          <label>
            Tolerancia vs cuota (%)
            <input
              type="number"
              min="0"
              max="100"
              step="0.5"
              value={toleranciaPctTexto}
              onChange={(e) => setToleranciaPctTexto(e.target.value)}
            />
          </label>
        )}

        <div className="flex items-end gap-2">
          <button
            type="submit"
            className="reportes-primario flex-1"
            disabled={simulando || leyendoArchivos || lotes.length === 0}
          >
            {simulando ? 'Simulando...' : 'Simular / Conciliar'}
          </button>
          <button
            type="button"
            className="reportes-excel"
            disabled={!respuesta || exportando}
            onClick={() => void exportarExcel()}
          >
            {exportando ? 'Exportando...' : 'Excel'}
          </button>
        </div>
      </form>

      {/* Bandeja persistida en localStorage */}
      <div className="mb-4 rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <strong>Bandeja de simulación (guardada en el navegador):</strong>{' '}
            {lotes.length} archivo(s) · {totalFilasCargadas.toLocaleString('es-AR')} filas (con
            duplicados conservados) · Total {formatPesos(totalImporteCargado)}
          </div>
          {lotes.length > 0 && (
            <button
              type="button"
              className="rounded border border-red-200 bg-white px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
              onClick={reiniciarSimulacion}
            >
              Reiniciar simulación
            </button>
          )}
        </div>

        {lotes.length > 0 && (
          <div className="mt-2 flex flex-wrap gap-2">
            {lotes.map((lote) => (
              <span
                key={lote.id}
                className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-700"
              >
                <span className="font-medium">{lote.archivo}</span>
                <span className="text-slate-500">
                  ({lote.cantidadFilas} filas · {formatPesos(lote.importeTotal)} ·{' '}
                  {lote.fechasDetectadas.join(', ')})
                </span>
                <button
                  type="button"
                  className="font-bold text-red-600 hover:text-red-800"
                  aria-label={`Quitar ${lote.archivo}`}
                  onClick={() => quitarLote(lote.id)}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
      </div>

      {aviso && (
        <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
          {aviso}
        </div>
      )}
      {error && <div className="reportes-error">{error}</div>}

      {!respuesta && !simulando && (
        <div className="reportes-vacio">
          Suba uno o varios archivos Excel (.xlsx) o CSV de rendición Catalinas. El sistema detecta
          automáticamente las columnas de DNI, nombre, importe y fecha, guarda la bandeja en el
          navegador y concilia en modo solo lectura contra Oracle.
        </div>
      )}

      {simulando && (
        <div className="reportes-vacio">
          Cruzando {totalFilasCargadas} filas contra cobrodetalle y prestamocuotas en Oracle...
        </div>
      )}

      {respuesta && !simulando && (
        <>
          <div className="reportes-resumen">
            <div>
              <span>Total Excels</span>
              <strong>{formatPesos(respuesta.resumen.total_importe_excel)}</strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.total_filas.toLocaleString('es-AR')} filas cargadas
              </span>
            </div>
            <div>
              <span>Ya imputado</span>
              <strong className="!text-[#166534]">
                {formatPesos(respuesta.resumen.importe_imputado_oracle)}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.imputadas_oracle} filas aplicadas en Oracle
              </span>
            </div>
            <div>
              <span>Pendiente de imputar</span>
              <strong className="!text-[#854d0e]">
                {formatPesos(respuesta.resumen.importe_falta_imputar_deuda)}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.falta_imputar_deuda} filas con deuda real
              </span>
            </div>
            <div>
              <span>Sobrante / Excedente</span>
              <strong className="!text-[#991b1b]">
                {formatPesos(
                  respuesta.resumen.importe_sobrante_saldado +
                    respuesta.resumen.importe_sobrante_post_simulacion
                )}
              </strong>
              <span className="text-xs text-slate-500">
                Ya saldado: {formatPesos(respuesta.resumen.importe_sobrante_saldado)} · Excedente:{' '}
                {formatPesos(respuesta.resumen.importe_sobrante_post_simulacion)}
              </span>
            </div>
            <div>
              <span>Saldo impago residual</span>
              <strong>{formatPesos(respuesta.resumen.saldo_mv_residual_dnis)}</strong>
              <span className="text-xs text-slate-500">
                Deuda inicial de estos DNIs: {formatPesos(respuesta.resumen.saldo_mv_inicial_dnis)}
              </span>
            </div>
          </div>

          {respuesta.lotes_detectados.length > 0 && (
            <div className="mb-3 flex flex-wrap gap-2 text-xs text-slate-600">
              <span className="font-semibold">Lotes Oracle detectados:</span>
              {respuesta.lotes_detectados.map((l, idx) => (
                <span
                  key={`${l.fecha_excel}-${l.idcobro ?? idx}`}
                  className="rounded bg-slate-100 px-2 py-0.5"
                >
                  {l.fecha_excel} (haber {l.periodo_haber ?? '-'}) →{' '}
                  {l.idcobro ? `lote #${l.idcobro} (rec ${l.fecha_recepcion})` : 'Sin lote cargado'}
                </span>
              ))}
            </div>
          )}

          <div className="reportes-resultado">
            <div className="reportes-barra">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={modoTabla === 'filas' ? 'reportes-primario' : 'reportes-excel'}
                  onClick={() => {
                    setModoTabla('filas');
                    setPagina(1);
                  }}
                >
                  Detalle Fila por Fila ({filasFiltradas.length})
                </button>
                <button
                  type="button"
                  className={modoTabla === 'prestamos' ? 'reportes-primario' : 'reportes-excel'}
                  onClick={() => {
                    setModoTabla('prestamos');
                    setPagina(1);
                  }}
                >
                  Préstamos Reconstruidos ({prestamosFiltrados.length})
                </button>
              </div>

              <div className="flex flex-wrap gap-2">
                {modoTabla === 'filas' && (
                  <select
                    aria-label="Filtrar categoría"
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    value={filtroCat}
                    onChange={(e) => {
                      setFiltroCat(e.target.value as FiltroCategoria);
                      setPagina(1);
                    }}
                  >
                    <option value="todas">Todos los resultados</option>
                    <option value="IMPUTADO_ORACLE">Ya imputado</option>
                    <option value="FALTA_IMPUTAR">Pendiente de imputar (tiene deuda)</option>
                    <option value="SOBRANTE_SALDADO">Posible sobrante (ya saldado)</option>
                    <option value="SOBRANTE_SIMULACION">
                      Excedente (deuda cubierta por rendiciones previas)
                    </option>
                    <option value="SIN_PRESTAMO">Sin préstamo Catalinas</option>
                  </select>
                )}

                <input
                  type="search"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  placeholder="Buscar DNI, nombre, archivo o préstamo..."
                  value={busqueda}
                  onChange={(e) => {
                    setBusqueda(e.target.value);
                    setPagina(1);
                  }}
                />
              </div>
            </div>

            <div className="reportes-tabla" tabIndex={0} aria-label="Conciliación Catalinas">
              {modoTabla === 'filas' ? (
                <table>
                  <thead>
                    <tr>
                      <th>Fecha / Fila</th>
                      <th>DNI</th>
                      <th>Persona</th>
                      <th className="text-right">Importe</th>
                      <th>Resultado</th>
                      <th>Cobrodetalle</th>
                      <th>Préstamo / Cuota</th>
                      <th>Observación</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filasFiltradas.slice(inicio, inicio + POR_PAGINA).map((f) => (
                      <tr key={`${f.archivo}-${f.fila_excel}-${f.dni}-${f.importe}`}>
                        <td>
                          <div>{f.fecha}</div>
                          <div className="text-xs text-slate-500">
                            {f.archivo} #{f.fila_excel}
                          </div>
                        </td>
                        <td>{f.dni}</td>
                        <td>{f.nombre ?? '-'}</td>
                        <td className="text-right font-semibold">{formatPesos(f.importe)}</td>
                        <td>
                          <span className={claseBadgeCategoriaConciliacion(f.categoria)}>
                            {etiquetaCategoriaConciliacion(f.categoria)}
                          </span>
                        </td>
                        <td>
                          <div>{f.estado_cobrodetalle}</div>
                          {f.idcobro && (
                            <div className="text-xs text-slate-500">
                              Lote #{f.idcobro} ({f.periodo_haber_lote ?? '-'})
                            </div>
                          )}
                        </td>
                        <td>
                          <div>{f.idprestamo ? `#${f.idprestamo}` : '-'}</div>
                          {f.cuota_asignada_periodo && (
                            <div className="text-xs text-slate-500">
                              Cuota(s): {f.cuota_asignada_periodo}
                            </div>
                          )}
                        </td>
                        <td className="text-xs">{f.observacion}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>DNI</th>
                      <th>Persona</th>
                      <th>Préstamo</th>
                      <th>Estado MV</th>
                      <th className="text-right">Saldo Inicial</th>
                      <th className="text-right">Imputado Oracle</th>
                      <th className="text-right">Imputado Sim.</th>
                      <th className="text-right">Saldo Residual</th>
                      <th className="text-right">Sobrante</th>
                    </tr>
                  </thead>
                  <tbody>
                    {prestamosFiltrados.slice(inicio, inicio + POR_PAGINA).map((p) => (
                      <tr key={p.idprestamo}>
                        <td>{p.dni}</td>
                        <td>{p.nombre_persona ?? '-'}</td>
                        <td>{p.idprestamo}</td>
                        <td>{p.estado_prestamo_mv}</td>
                        <td className="text-right">{formatPesos(p.saldo_mv_inicial)}</td>
                        <td className="text-right text-emerald-700">
                          {formatPesos(p.importe_imputado_oracle)}
                        </td>
                        <td className="text-right text-amber-800">
                          {formatPesos(p.importe_simulado)}
                        </td>
                        <td className="text-right font-semibold">
                          {formatPesos(p.saldo_mv_residual)}
                        </td>
                        <td className="text-right font-semibold text-red-700">
                          {formatPesos(p.importe_sobrante)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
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
