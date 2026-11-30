import { useMemo, useState } from 'react';
import type { ReactNode } from 'react';
import { ApiError } from '../../services/api/client';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import {
  claseBadgeEstadoCuotaMv,
  construirPayloadCartera,
  construirTablaExcelCarteraCuotas,
  etiquetaEstadoCuotaMv,
  FILTROS_CARTERA_INICIALES,
} from './catalinasCartera';
import type {
  CatalinasCarteraCuotaItem,
  CatalinasCarteraResponse,
  EstadoCuotaMv,
  FiltrosCarteraCatalinasForm,
} from './catalinasCartera';
import { consultarCatalinasCartera } from './reportesExtraApi';

const POR_PAGINA = 50;

type FiltroEstadoCuota = 'todos' | EstadoCuotaMv | 'CON_ERRORES';

function formatearPeriodo(periodo: string): string {
  return periodo.length === 6 ? `${periodo.slice(0, 4)}-${periodo.slice(4, 6)}` : periodo;
}

interface CatalinasCarteraViewProps {
  selectorReporte?: ReactNode;
}

export function CatalinasCarteraView({ selectorReporte }: CatalinasCarteraViewProps) {
  const [filtros, setFiltros] = useState<FiltrosCarteraCatalinasForm>(FILTROS_CARTERA_INICIALES);
  const [respuesta, setRespuesta] = useState<CatalinasCarteraResponse | null>(null);
  const [filtroEstado, setFiltroEstado] = useState<FiltroEstadoCuota>('todos');
  const [busqueda, setBusqueda] = useState('');
  const [pagina, setPagina] = useState(1);
  const [cargando, setCargando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ejecutarConsulta = async (event?: React.FormEvent) => {
    event?.preventDefault();
    const { payload, error: errVal } = construirPayloadCartera(filtros);
    if (errVal || !payload) {
      setError(errVal || 'Revise los parámetros de búsqueda.');
      return;
    }

    setCargando(true);
    setError(null);
    setPagina(1);
    try {
      const data = await consultarCatalinasCartera(payload);
      setRespuesta(data);
    } catch (err) {
      setError(
        err instanceof ApiError || err instanceof Error
          ? err.message
          : 'No se pudo consultar la cartera Catalinas en Oracle.'
      );
    } finally {
      setCargando(false);
    }
  };

  const cuotasFiltradas = useMemo<CatalinasCarteraCuotaItem[]>(() => {
    if (!respuesta) return [];
    const term = busqueda.trim().toLowerCase();
    return respuesta.cuotas.filter((c) => {
      if (filtroEstado === 'CON_ERRORES') {
        if (c.cant_errores <= 0) return false;
      } else if (filtroEstado !== 'todos' && c.estado_cuota !== filtroEstado) {
        return false;
      }
      if (!term) return true;
      return (
        c.dni.includes(term) ||
        (c.nombre_persona ?? '').toLowerCase().includes(term) ||
        String(c.idprestamo).includes(term) ||
        c.periodo_haber.includes(term) ||
        (c.detalle_error ?? '').toLowerCase().includes(term)
      );
    });
  }, [respuesta, filtroEstado, busqueda]);

  const totalPaginas = Math.max(1, Math.ceil(cuotasFiltradas.length / POR_PAGINA));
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
        'Detalle Cuotas',
        construirTablaExcelCarteraCuotas(cuotasFiltradas)
      );
      await descargarLibroExcel(libro, 'reporte_extra_cuotas_catalinas.xlsx');
    } catch (err) {
      setError(
        err instanceof Error
          ? `No se pudo generar el Excel: ${err.message}`
          : 'Error al exportar Excel.'
      );
    } finally {
      setExportando(false);
    }
  };

  return (
    <>
      <form className="reportes-filtros" onSubmit={(e) => void ejecutarConsulta(e)}>
        {selectorReporte}

        <label className="reportes-buscar">
          DNIs separados por coma (vacío = toda la cartera)
          <input
            type="text"
            placeholder="Ej: 28690479, 34776005, 22145966"
            value={filtros.dnis}
            onChange={(e) => setFiltros({ ...filtros, dnis: e.target.value })}
          />
        </label>

        <label>
          ID Préstamo (opcional)
          <input
            type="number"
            min="1"
            placeholder="Ej: 337410"
            value={filtros.idprestamo}
            onChange={(e) => setFiltros({ ...filtros, idprestamo: e.target.value })}
          />
        </label>

        <label>
          Período haber desde (opcional)
          <input
            type="month"
            value={filtros.periodoDesde}
            onChange={(e) => setFiltros({ ...filtros, periodoDesde: e.target.value })}
          />
        </label>

        <label>
          Período haber hasta (opcional)
          <input
            type="month"
            value={filtros.periodoHasta}
            onChange={(e) => setFiltros({ ...filtros, periodoHasta: e.target.value })}
          />
        </label>

        <label>
          Alcance cartera
          <select
            value={filtros.soloConNovedades ? 'S' : 'N'}
            onChange={(e) => setFiltros({ ...filtros, soloConNovedades: e.target.value === 'S' })}
          >
            <option value="S">Solo con saldo impago o errores</option>
            <option value="N">Toda la cartera (incluye al día)</option>
          </select>
        </label>

        <div className="flex items-end gap-2">
          <button type="submit" className="reportes-primario flex-1" disabled={cargando}>
            {cargando ? 'Consultando Cartera...' : 'Consultar Cartera'}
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
          Presione <strong>Consultar Cartera</strong> para ver el detalle cuota por cuota de{' '}
          <code>prestamocuotas</code> cruzado con <code>cobrodetalle</code> en modo solo lectura.
        </div>
      )}

      {cargando && (
        <div className="reportes-vacio">
          Consultando cuotas y cobros de Catalinas en Oracle (solo lectura)...
        </div>
      )}

      {respuesta && !cargando && (
        <>
          <div className="reportes-resumen">
            <div>
              <span>Saldo total</span>
              <strong>{formatPesos(respuesta.resumen.saldo_total_cartera)}</strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.total_prestamos.toLocaleString('es-AR')}{' '}
                {respuesta.resumen.total_prestamos === 1 ? 'préstamo' : 'préstamos'} · Aplicado:{' '}
                {formatPesos(respuesta.resumen.total_aplicado_cobros)}
              </span>
            </div>
            <div>
              <span>Saldo impago real</span>
              <strong className="!text-[#991b1b]">
                {formatPesos(respuesta.resumen.saldo_impago_mv_total)}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.prestamos_con_saldo.toLocaleString('es-AR')}{' '}
                {respuesta.resumen.prestamos_con_saldo === 1
                  ? 'préstamo con saldo'
                  : 'préstamos con saldo'}
              </span>
            </div>
          </div>

          <div className="reportes-resultado">
            <div className="reportes-barra">
              <div className="text-sm text-slate-600">
                Detalle por cuota: mostrando {cuotasFiltradas.length.toLocaleString('es-AR')} de{' '}
                {respuesta.cuotas.length.toLocaleString('es-AR')} cuotas
              </div>

              <div className="flex flex-wrap gap-2">
                <select
                  aria-label="Filtrar estado de cuota"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  value={filtroEstado}
                  onChange={(e) => {
                    setFiltroEstado(e.target.value as FiltroEstadoCuota);
                    setPagina(1);
                  }}
                >
                  <option value="todos">Todos los estados</option>
                  <option value="IMPAGA">Impagas</option>
                  <option value="PAGO_PARCIAL">Pago parcial</option>
                  <option value="SALDADA">Saldadas</option>
                  <option value="CON_ERRORES">Con errores</option>
                </select>

                <input
                  type="search"
                  className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm"
                  placeholder="Filtrar por DNI, nombre, préstamo o período..."
                  value={busqueda}
                  onChange={(e) => {
                    setBusqueda(e.target.value);
                    setPagina(1);
                  }}
                />
              </div>
            </div>

            <div className="reportes-tabla" tabIndex={0} aria-label="Detalle de cuotas Catalinas">
              <table>
                <thead>
                  <tr>
                    <th>DNI</th>
                    <th>Persona</th>
                    <th>Préstamo</th>
                    <th>N° Cuota</th>
                    <th>Período</th>
                    <th>Estado cuota</th>
                    <th className="text-right">Cuota</th>
                    <th className="text-right">Saldo</th>
                    <th className="text-right">Aplicado</th>
                    <th>Últ. cobro</th>
                    <th>Errores</th>
                  </tr>
                </thead>
                <tbody>
                  {cuotasFiltradas.slice(inicio, inicio + POR_PAGINA).map((c) => (
                    <tr key={`${c.idprestamo}-${c.idcuota}-${c.periodo_haber}`}>
                      <td>{c.dni}</td>
                      <td>{c.nombre_persona ?? '-'}</td>
                      <td>
                        {c.idprestamo}
                        <div className="text-xs text-slate-500">{c.estado_prestamo}</div>
                      </td>
                      <td>{c.plazo > 0 ? `${c.idcuota} / ${c.plazo}` : c.idcuota}</td>
                      <td>{formatearPeriodo(c.periodo_haber)}</td>
                      <td>
                        <span className={claseBadgeEstadoCuotaMv(c.estado_cuota)}>
                          {etiquetaEstadoCuotaMv(c.estado_cuota)}
                        </span>
                      </td>
                      <td className="text-right">{formatPesos(c.importe_cuota)}</td>
                      <td className="text-right font-semibold">{formatPesos(c.saldo_cuota)}</td>
                      <td className="text-right">{formatPesos(c.importe_aplicado)}</td>
                      <td>
                        {c.ultimo_idcobro
                          ? `#${c.ultimo_idcobro} (${c.ultima_fecha_cobro ?? '-'})${
                              c.ultimo_tipo_cobro ? ` · ${c.ultimo_tipo_cobro}` : ''
                            }`
                          : '-'}
                      </td>
                      <td>
                        {c.cant_errores > 0
                          ? `${formatPesos(c.importe_errores)} (${c.detalle_error ?? 'Error'})`
                          : '-'}
                      </td>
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
