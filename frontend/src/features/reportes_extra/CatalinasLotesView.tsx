import { useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError } from '../../services/api/client';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import {
  claseBadgeClasificacionLote,
  claseBadgeEstadoDetalleLote,
  construirPayloadLotes,
  construirTablaExcelDetalleLote,
  construirTablaExcelLotes,
  etiquetaClasificacionLote,
  FILTROS_LOTES_INICIALES,
} from './catalinasLotes';
import type {
  CatalinasLoteAuditoriaItem,
  CatalinasLoteDetalleItem,
  CatalinasLoteDetalleResponse,
  CatalinasLotesResponse,
  ClasificacionLote,
  EstadoDetalleLote,
  FiltrosLotesHuarpesForm,
} from './catalinasLotes';
import { listarLotesHuarpesCatalinas, obtenerDetalleLoteHuarpes } from './reportesExtraApi';

const POR_PAGINA = 50;

type FiltroClasif = 'todas' | ClasificacionLote | 'CON_ALERTAS';
type FiltroEstadoDet = 'todos' | EstadoDetalleLote;

function formatearPeriodo(periodo: string | null): string {
  if (!periodo) return 'Sin período';
  return periodo.length === 6 ? `${periodo.slice(0, 4)}-${periodo.slice(4, 6)}` : periodo;
}

interface CatalinasLotesViewProps {
  selectorReporte?: ReactNode;
}

export function CatalinasLotesView({ selectorReporte }: CatalinasLotesViewProps) {
  const [filtros, setFiltros] = useState<FiltrosLotesHuarpesForm>(FILTROS_LOTES_INICIALES);
  const [respuesta, setRespuesta] = useState<CatalinasLotesResponse | null>(null);
  const [detalleActivo, setDetalleActivo] = useState<CatalinasLoteDetalleResponse | null>(null);
  const [filtroClasif, setFiltroClasif] = useState<FiltroClasif>('todas');
  const [filtroEstadoDet, setFiltroEstadoDet] = useState<FiltroEstadoDet>('todos');
  const [busqueda, setBusqueda] = useState('');
  const [pagina, setPagina] = useState(1);
  const [cargando, setCargando] = useState(false);
  const [cargandoDetalle, setCargandoDetalle] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ejecutarConsulta = async (event?: React.FormEvent) => {
    event?.preventDefault();
    const { payload, error: errVal } = construirPayloadLotes(filtros);
    if (errVal || !payload) {
      setError(errVal || 'Revise los parámetros de búsqueda.');
      return;
    }

    setCargando(true);
    setError(null);
    setDetalleActivo(null);
    setPagina(1);
    try {
      const data = await listarLotesHuarpesCatalinas(payload);
      setRespuesta(data);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : 'No se pudo consultar los lotes de Huarpes en Oracle.'
      );
    } finally {
      setCargando(false);
    }
  };

  const abrirDetalleLote = async (idcobro: number) => {
    setCargandoDetalle(true);
    setError(null);
    setFiltroEstadoDet('todos');
    setBusqueda('');
    setPagina(1);
    try {
      const data = await obtenerDetalleLoteHuarpes(idcobro);
      setDetalleActivo(data);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : `No se pudo cargar el detalle del lote #${idcobro}.`
      );
    } finally {
      setCargandoDetalle(false);
    }
  };

  const lotesFiltrados = useMemo<CatalinasLoteAuditoriaItem[]>(() => {
    if (!respuesta) return [];
    const term = busqueda.trim().toLowerCase();
    return respuesta.lotes.filter((l) => {
      if (filtroClasif === 'CON_ALERTAS' && l.alertas.length === 0) return false;
      if (filtroClasif !== 'todas' && filtroClasif !== 'CON_ALERTAS' && l.clasificacion !== filtroClasif) {
        return false;
      }
      if (!term) return true;
      return (
        String(l.idcobro).includes(term) ||
        (l.periodo_haber ?? '').includes(term) ||
        l.tipo_cobro.toLowerCase().includes(term) ||
        l.alertas.some((a) => a.toLowerCase().includes(term))
      );
    });
  }, [respuesta, filtroClasif, busqueda]);

  const filasDetalleFiltradas = useMemo<CatalinasLoteDetalleItem[]>(() => {
    if (!detalleActivo) return [];
    const term = busqueda.trim().toLowerCase();
    return detalleActivo.filas.filter((f) => {
      if (filtroEstadoDet !== 'todos' && f.estado !== filtroEstadoDet) return false;
      if (!term) return true;
      return (
        f.dni.includes(term) ||
        (f.nombre_persona ?? '').toLowerCase().includes(term) ||
        String(f.idprestamo ?? '').includes(term) ||
        (f.periodo_cuota ?? '').includes(term) ||
        (f.detalle_error ?? '').toLowerCase().includes(term)
      );
    });
  }, [detalleActivo, filtroEstadoDet, busqueda]);

  const totalItems = detalleActivo ? filasDetalleFiltradas.length : lotesFiltrados.length;
  const totalPaginas = Math.max(1, Math.ceil(totalItems / POR_PAGINA));
  const paginaActual = Math.min(pagina, totalPaginas);
  const inicio = (paginaActual - 1) * POR_PAGINA;

  const exportarExcel = async () => {
    if (!respuesta) return;
    setExportando(true);
    try {
      const ExcelJS = (await import('exceljs')).default;
      const libro = new ExcelJS.Workbook();
      if (detalleActivo) {
        agregarTablaExcel(
          libro,
          `Lote ${detalleActivo.idcobro}`,
          construirTablaExcelDetalleLote({ ...detalleActivo, filas: filasDetalleFiltradas })
        );
        await descargarLibroExcel(libro, `detalle_lote_huarpes_${detalleActivo.idcobro}.xlsx`);
      } else {
        agregarTablaExcel(libro, 'Lotes Huarpes', construirTablaExcelLotes(lotesFiltrados));
        await descargarLibroExcel(libro, 'auditoria_lotes_huarpes_catalinas.xlsx');
      }
    } catch (err) {
      setError(err instanceof Error ? `No se pudo generar el Excel: ${err.message}` : 'Error al exportar.');
    } finally {
      setExportando(false);
    }
  };

  return (
    <>
      <form className="reportes-filtros" onSubmit={(e) => void ejecutarConsulta(e)}>
        {selectorReporte}

        <label>
          Período desde
          <input
            type="month"
            required
            value={filtros.periodoDesde}
            onChange={(e) => setFiltros({ ...filtros, periodoDesde: e.target.value })}
          />
        </label>

        <label>
          Período hasta (opcional)
          <input
            type="month"
            value={filtros.periodoHasta}
            onChange={(e) => setFiltros({ ...filtros, periodoHasta: e.target.value })}
          />
        </label>

        <label>
          Incluir cancelaciones (período nulo)
          <select
            value={filtros.incluirCancelaciones ? 'S' : 'N'}
            onChange={(e) =>
              setFiltros({ ...filtros, incluirCancelaciones: e.target.value === 'S' })
            }
          >
            <option value="S">Sí</option>
            <option value="N">No</option>
          </select>
        </label>

        <div className="flex items-end gap-2">
          <button type="submit" className="reportes-primario flex-1" disabled={cargando}>
            {cargando ? 'Consultando...' : 'Consultar Lotes'}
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

      {error && <div className="reportes-error">{error}</div>}

      {!respuesta && !cargando && !error && (
        <div className="reportes-vacio">
          Configure el rango de períodos y presione <strong>Consultar Lotes</strong> para auditar
          todos los lotes (<code>IDCOBRO</code>) de Huarpes Canal 12 con actividad Catalinas y ver
          sus detalles internos.
        </div>
      )}

      {(cargando || cargandoDetalle) && (
        <div className="reportes-vacio">
          {cargandoDetalle
            ? 'Cargando detalle interno del lote en Oracle...'
            : 'Consultando lotes de Huarpes en Oracle (solo lectura)...'}
        </div>
      )}

      {respuesta && !cargando && !cargandoDetalle && (
        <>
          {respuesta.meses_sin_lote.length > 0 && !detalleActivo && (
            <div className="mb-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
              <strong>Meses sin ningún lote cargado en Oracle:</strong>{' '}
              {respuesta.meses_sin_lote.map((m) => formatearPeriodo(m)).join(', ')}
            </div>
          )}

          <div className="reportes-resumen">
            <div>
              <span>Lotes Huarpes</span>
              <strong>{respuesta.resumen.total_lotes.toLocaleString('es-AR')}</strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.lotes_masivos} masivos · {respuesta.resumen.lotes_secundarios}{' '}
                secundarios · {respuesta.resumen.lotes_cancelacion} cancelaciones
              </span>
            </div>
            <div>
              <span>Aplicado Catalinas</span>
              <strong className="!text-[#166534]">
                {formatPesos(respuesta.resumen.importe_aplicado_total)}
              </strong>
              <span className="text-xs text-slate-500">Solo Canal 12 · Prestador 68</span>
            </div>
            <div>
              <span>Errores 68 en lotes</span>
              <strong className="!text-[#991b1b]">
                {formatPesos(respuesta.resumen.importe_errores_68_total)}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.lotes_con_alertas} lotes con alertas detectadas
              </span>
            </div>
          </div>

          <div className="reportes-resultado">
            <div className="reportes-barra">
              {detalleActivo ? (
                <div className="flex flex-wrap items-center gap-2 text-sm">
                  <button
                    type="button"
                    className="reportes-excel"
                    onClick={() => {
                      setDetalleActivo(null);
                      setBusqueda('');
                      setPagina(1);
                    }}
                  >
                    ← Volver a lotes
                  </button>
                  <strong>
                    Lote #{detalleActivo.idcobro} ({formatearPeriodo(detalleActivo.periodo_haber)} ·{' '}
                    {detalleActivo.fecha_recepcion ?? '-'} · {detalleActivo.tipo_cobro})
                  </strong>
                  <span className="text-xs text-slate-500">
                    {detalleActivo.total_filas} filas · Aplicado{' '}
                    {formatPesos(detalleActivo.importe_aplicado)} · Error{' '}
                    {formatPesos(detalleActivo.importe_error)}
                  </span>
                </div>
              ) : (
                <div className="text-sm text-slate-600">
                  Mostrando {lotesFiltrados.length} de {respuesta.lotes.length} lotes · Haga clic en
                  un <strong>ID Lote</strong> para inspeccionar sus registros Catalinas.
                </div>
              )}

              <div className="flex flex-wrap gap-2">
                {detalleActivo ? (
                  <select
                    aria-label="Filtrar estado del detalle"
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    value={filtroEstadoDet}
                    onChange={(e) => {
                      setFiltroEstadoDet(e.target.value as FiltroEstadoDet);
                      setPagina(1);
                    }}
                  >
                    <option value="todos">Todos los estados</option>
                    <option value="APLICADO">Aplicado</option>
                    <option value="ERROR">Error</option>
                    <option value="SIN_APLICAR">Sin aplicar</option>
                  </select>
                ) : (
                  <select
                    aria-label="Filtrar tipo de lote"
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                    value={filtroClasif}
                    onChange={(e) => {
                      setFiltroClasif(e.target.value as FiltroClasif);
                      setPagina(1);
                    }}
                  >
                    <option value="todas">Todos los lotes</option>
                    <option value="CON_ALERTAS">Solo con alertas</option>
                    <option value="MASIVO">Masivo Huarpes</option>
                    <option value="SECUNDARIO">Secundario / Reimputación</option>
                    <option value="CANCELACION">Cancelación anticipada</option>
                    <option value="MANUAL">Cobro manual</option>
                  </select>
                )}

                <input
                  type="search"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  placeholder={
                    detalleActivo
                      ? 'Buscar DNI, persona, préstamo o error...'
                      : 'Buscar ID lote, período o alerta...'
                  }
                  value={busqueda}
                  onChange={(e) => {
                    setBusqueda(e.target.value);
                    setPagina(1);
                  }}
                />
              </div>
            </div>

            <div className="reportes-tabla" tabIndex={0} aria-label="Auditoría Lotes Huarpes">
              {detalleActivo ? (
                <table>
                  <thead>
                    <tr>
                      <th>Reg</th>
                      <th>DNI</th>
                      <th>Persona</th>
                      <th>Préstamo</th>
                      <th>Período cuota</th>
                      <th className="text-right">Importe</th>
                      <th>Estado</th>
                      <th>Detalle / Error</th>
                    </tr>
                  </thead>
                  <tbody>
                    {filasDetalleFiltradas.slice(inicio, inicio + POR_PAGINA).map((f) => (
                      <tr key={f.idcobroreg}>
                        <td>#{f.idcobroreg}</td>
                        <td>{f.dni}</td>
                        <td>{f.nombre_persona ?? '-'}</td>
                        <td>{f.idprestamo ? `#${f.idprestamo}` : '-'}</td>
                        <td>{formatearPeriodo(f.periodo_cuota)}</td>
                        <td className="text-right font-semibold">{formatPesos(f.importe)}</td>
                        <td>
                          <span className={claseBadgeEstadoDetalleLote(f.estado)}>{f.estado}</span>
                        </td>
                        <td className="text-xs">
                          {f.detalle_error ?? (f.estado === 'APLICADO' ? 'APLICADO' : '-')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              ) : (
                <table>
                  <thead>
                    <tr>
                      <th>ID Lote</th>
                      <th>Período</th>
                      <th>Recepción</th>
                      <th>Clasificación</th>
                      <th>Reg. lote</th>
                      <th className="text-right">Aplicado 68</th>
                      <th className="text-right">Errores 68</th>
                      <th>Cuotas tocadas</th>
                      <th>Alertas</th>
                    </tr>
                  </thead>
                  <tbody>
                    {lotesFiltrados.slice(inicio, inicio + POR_PAGINA).map((l) => (
                      <tr key={l.idcobro}>
                        <td>
                          <button
                            type="button"
                            className="font-semibold text-blue-700 underline"
                            onClick={() => void abrirDetalleLote(l.idcobro)}
                          >
                            #{l.idcobro}
                          </button>
                        </td>
                        <td>{formatearPeriodo(l.periodo_haber)}</td>
                        <td>{l.fecha_recepcion ?? '-'}</td>
                        <td>
                          <span className={claseBadgeClasificacionLote(l.clasificacion)}>
                            {etiquetaClasificacionLote(l.clasificacion)}
                          </span>
                        </td>
                        <td>{l.cant_registros_lote.toLocaleString('es-AR')}</td>
                        <td className="text-right">
                          <div className="font-semibold text-emerald-700">
                            {formatPesos(l.importe_aplicado_68)}
                          </div>
                          <div className="text-xs text-slate-500">{l.filas_aplicadas_68} filas</div>
                        </td>
                        <td className="text-right">
                          {l.filas_error_68 + l.filas_sin_aplicar_68 > 0 ? (
                            <>
                              <div className="font-semibold text-red-700">
                                {formatPesos(l.importe_error_68 + l.importe_sin_aplicar_68)}
                              </div>
                              <div className="text-xs text-slate-500">
                                {l.filas_error_68 + l.filas_sin_aplicar_68} filas
                              </div>
                            </>
                          ) : (
                            '-'
                          )}
                        </td>
                        <td className="text-xs">
                          {l.cuota_min_periodo && l.cuota_max_periodo
                            ? `${formatearPeriodo(l.cuota_min_periodo)} → ${formatearPeriodo(l.cuota_max_periodo)}`
                            : '-'}
                        </td>
                        <td className="text-xs text-amber-900">
                          {l.alertas.length > 0 ? l.alertas.join(' · ') : '-'}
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
