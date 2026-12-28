import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { construirReporte, CONCEPTOS_CAIDA, hoyArgentina, TIPOS_REPORTE } from './reportes';
import type {
  Columna,
  ConceptoCaida,
  FiltroCuotaCaida,
  FiltrosReporte,
  Reporte,
  TablaReporte,
  TipoReporte,
  Valor
} from './reportes';
import { cargarCartera, cargarCuotasSocialesPeriodo } from './reportesApi';
import { descargarReporte } from './exportarReporte';
import {
  construirReportePersonasInactivas,
  FILTROS_PERSONAS_INACTIVAS_VACIOS,
  obtenerEstadosPersonasInactivas,
  RANGOS_PERSONAS_INACTIVAS
} from './personasInactivas';
import type { FiltrosPersonasInactivas, PersonaInactivaSQL } from './personasInactivas';
import { formatMoney, formatPct } from '../../utils/formatters';
import { apiClient } from '../../services/api/client';
import type { CuotaSocialReporteItem } from '../../types/cuotaSocial';
import type { Prestamo } from '../../types/prestamo';
import { PrestamoDetalleModal } from '../../components/prestamos/PrestamoDetalleModal';
import { PadronGestion } from './PadronGestion';
import './reportes.css';
import { RevisarCobradosPanel } from './RevisarCobradosPanel';
import { ProyeccionCuotaSocialPanel } from './ProyeccionCuotaSocialPanel';
import { PresentacionesReportePanel } from './PresentacionesReportePanel';

function mostrar(valor: Valor | undefined, columna: Columna): string {
  if (valor === null || valor === undefined)
    return columna.key === 'ultimoPago'
      ? 'Sin pagos registrados'
      : 'No disponible';
  if (columna.tipo === 'pesos') return formatMoney(Number(valor) * 100);
  if (columna.tipo === 'dinero') return formatMoney(Number(valor));
  if (columna.tipo === 'porcentaje') return formatPct(valor);
  if (columna.tipo === 'fecha-hora') {
    const [fecha, hora] = String(valor).split('T');
    return `${fecha.split('-').reverse().join('/')} ${hora ?? ''}`.trim();
  }
  if (columna.tipo === 'fecha')
    return String(valor).split('-').reverse().join('/');
  return String(valor);
}

function AnexoReporte({ tabla }: { tabla: TablaReporte }) {
  const [pagina, setPagina] = useState(1);
  const paginas = Math.max(1, Math.ceil(tabla.filas.length / 50));
  return (
    <div className="reportes-resultado">
      <div className="reportes-barra">
        <div>
          <h3>{tabla.titulo}</h3>
          <p>
            {tabla.filas.length.toLocaleString('es-AR')} cuotas · El Excel
            incluye el cronograma completo.
          </p>
        </div>
      </div>
      <div className="reportes-tabla" tabIndex={0} aria-label={tabla.titulo}>
        <table>
          <thead>
            <tr>
              {tabla.columnas.map((c) => (
                <th key={c.key} scope="col">
                  {c.titulo}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {tabla.filas.slice((pagina - 1) * 50, pagina * 50).map((fila) => (
              <tr key={`${fila.prestamo}-${fila.cuota}`}>
                {tabla.columnas.map((c) => (
                  <td
                    key={c.key}
                    className={
                      c.tipo === 'dinero' || c.tipo === 'numero'
                        ? 'reportes-numerico'
                        : ''
                    }
                  >
                    {mostrar(fila[c.key], c)}
                  </td>
                ))}
              </tr>
            ))}
            {!tabla.filas.length && (
              <tr>
                <td
                  colSpan={tabla.columnas.length}
                  className="reportes-sin-datos"
                >
                  Sin cuotas para los filtros seleccionados.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="reportes-paginacion">
        <span>
          Página {pagina} de {paginas} · 50 cuotas por página.
        </span>
        <div>
          <button
            type="button"
            disabled={pagina === 1}
            onClick={() => setPagina((p) => p - 1)}
          >
            Anterior
          </button>
          <button
            type="button"
            disabled={pagina >= paginas}
            onClick={() => setPagina((p) => p + 1)}
          >
            Siguiente
          </button>
        </div>
      </div>
    </div>
  );
}

export function ReportesPanel({
  prestamoInicialId
}: {
  prestamoInicialId?: string;
}) {
  const hoy = hoyArgentina();
  const [anio, mes] = hoy.split('-').map(Number);
  const finMes = `${hoy.slice(0, 7)}-${new Date(Date.UTC(anio, mes, 0)).getUTCDate()}`;
  const [filtros, setFiltros] = useState<FiltrosReporte>({
    tipo: 'otorgados',
    desde: `${hoy.slice(0, 7)}-01`,
    hasta: finMes,
    buscar: prestamoInicialId ?? '',
    numeroPrestamo: '',
    estadoPrestamo: '',
    estadoCuota: '',
    conceptoCaida: 'PRESTAMO',
    filtroCuota: 'todas',
    numeroCuota: '',
    todoPeriodo: true
  });
  const [periodoOracle, setPeriodoOracle] = useState({ desde: '', hasta: '' });
  const [filtrosInactivas, setFiltrosInactivas] = useState(FILTROS_PERSONAS_INACTIVAS_VACIOS);
  const filtrosIniciales = useRef(filtros);
  const [resultado, setResultado] = useState<{
    reporte: Reporte;
    filtros: FiltrosReporte;
    generado: string;
    cartera: Prestamo[];
    cuotasSociales: CuotaSocialReporteItem[];
  } | null>(null);
  const [cargando, setCargando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [progreso, setProgreso] = useState(0);
  const [error, setError] = useState('');
  const [pagina, setPagina] = useState(1);
  const peticion = useRef<AbortController | null>(null);
  const peticionDetalle = useRef<AbortController | null>(null);
  const [prestamoSeleccionado, setPrestamoSeleccionado] =
    useState<Prestamo | null>(null);
  const [cargandoDetalle, setCargandoDetalle] = useState<string | null>(null);

  function cambiar(cambios: Partial<FiltrosReporte>, usarFechasOracle = false) {
    if (cambios.tipo === 'cobranzas-oracle') {
      setPeriodoOracle(usarFechasOracle ? { desde: filtros.desde, hasta: filtros.hasta } : { desde: '', hasta: '' });
    }
    peticion.current?.abort();
    peticion.current = null;
    peticionDetalle.current?.abort();
    setCargandoDetalle(null);
    setPrestamoSeleccionado(null);
    setCargando(false);
    const siguientes = { ...filtros, ...cambios };
    if (cambios.tipo === 'personas-inactivas') {
      siguientes.buscar = '';
      setFiltrosInactivas(FILTROS_PERSONAS_INACTIVAS_VACIOS);
    }
    setFiltros(siguientes);
    setResultado(null);
    setError('');
    setPagina(1);
    if (cambios.tipo === 'personas-inactivas') void consultar(siguientes);
  }

  function cambiarFiltrosInactivas(cambios: Partial<FiltrosPersonasInactivas>) {
    setFiltrosInactivas((previos) => ({ ...previos, ...cambios }));
    setPagina(1);
  }

  const consultar = useCallback(async (consulta: FiltrosReporte) => {
    if (
      consulta.tipo !== 'padron' && consulta.tipo !== 'personas-inactivas' && !(consulta.tipo === 'otorgados' && consulta.todoPeriodo) &&
      (!consulta.desde || !consulta.hasta || consulta.desde > consulta.hasta)
    ) {
      setError('Seleccioná un período válido.');
      return;
    }
    if (
      consulta.tipo === 'caida' &&
      (consulta.conceptoCaida ?? 'PRESTAMO') !== 'CUOTA_SOCIAL' &&
      consulta.filtroCuota === 'especifica' &&
      (!Number.isInteger(Number(consulta.numeroCuota)) || Number(consulta.numeroCuota) < 1)
    ) {
      setError('Ingresá un número de cuota válido (1 o mayor).');
      return;
    }
    peticion.current?.abort();
    const control = new AbortController();
    peticion.current = control;
    setCargando(true);
    setError('');
    setResultado(null);
    setProgreso(0);
    setPagina(1);
    try {
      if (consulta.tipo === 'personas-inactivas') {
        const personas = await apiClient<PersonaInactivaSQL[]>('/api/v1/personas/no-activas', { signal: control.signal });
        if (control.signal.aborted) return;
        setResultado({ reporte: construirReportePersonasInactivas(personas, ''), filtros: { ...consulta }, generado: new Date().toISOString(), cartera: [], cuotasSociales: [] });
        return;
      }
      if (consulta.tipo === 'padron') {
        const personas = await apiClient<{ id: number; socio: number | null; apellido: string | null; nombre: string; documento: string | null; cuil: string | null; observacion: string }[]>('/api/v1/personas/padron-cooperativa', { signal: control.signal });
        if (control.signal.aborted) return;
        const buscar = consulta.buscar.trim().toLocaleLowerCase('es');
        const filas = personas.filter(p => !buscar || [p.id, p.socio, p.apellido, p.nombre, p.documento, p.cuil].some(v => String(v ?? '').toLocaleLowerCase('es').includes(buscar))).map(p => ({ ...p }));
        setResultado({ reporte: { titulo: 'Padrón socios cooperativa', columnas: [{ key: 'id', titulo: 'ID persona', tipo: 'numero' }, { key: 'socio', titulo: 'N° socio', tipo: 'numero' }, { key: 'apellido', titulo: 'Apellido' }, { key: 'nombre', titulo: 'Nombre' }, { key: 'documento', titulo: 'Documento' }, { key: 'cuil', titulo: 'CUIL' }, { key: 'observacion', titulo: 'Observación' }], filas, resumen: [{ titulo: 'Socios', valor: filas.length }], notas: ['Personas cuya observación contiene En Padrón de May.'], advertencias: [] }, filtros: { ...consulta }, generado: new Date().toISOString(), cartera: [], cuotasSociales: [] });
        return;
      }
      const conceptoCaida = consulta.conceptoCaida ?? 'PRESTAMO';
      const necesitaCartera = !(consulta.tipo === 'caida' && conceptoCaida === 'CUOTA_SOCIAL');
      const necesitaCuotasSociales = consulta.tipo === 'caida' && conceptoCaida !== 'PRESTAMO';
      const [cartera, cuotasSociales] = await Promise.all([
        necesitaCartera
          ? cargarCartera(control.signal, (cantidad) => {
              if (!control.signal.aborted) setProgreso(cantidad);
            }, consulta.tipo === 'cobranzas')
          : Promise.resolve<Prestamo[]>([]),
        necesitaCuotasSociales
          ? cargarCuotasSocialesPeriodo(consulta.desde, consulta.hasta, control.signal)
          : Promise.resolve<CuotaSocialReporteItem[]>([]),
      ]);
      if (control.signal.aborted) return;
      const generado = new Date().toISOString();
      setResultado({
        reporte: construirReporte(cartera, consulta, undefined, cuotasSociales),
        filtros: { ...consulta },
        generado,
        cartera,
        cuotasSociales,
      });
    } catch (err) {
      if (control.signal.aborted) return;
      control.abort();
      if (peticion.current === control)
        setError(
          err instanceof Error
            ? err.message
            : 'No se pudo generar el reporte. Reintentá la consulta.'
        );
    } finally {
      if (peticion.current === control) setCargando(false);
    }
  }, []);

  useEffect(() => {
    void consultar(filtrosIniciales.current);
    return () => {
      peticion.current?.abort();
      peticionDetalle.current?.abort();
    };
  }, [consultar]);

  useEffect(() => {
    if (prestamoInicialId) void verDetalle(prestamoInicialId);
  }, [prestamoInicialId]);

  async function verDetalle(id: string) {
    peticionDetalle.current?.abort();
    const control = new AbortController();
    peticionDetalle.current = control;
    setCargandoDetalle(id);
    setError('');
    try {
      const detalle = await apiClient<Prestamo>(
        `/api/v1/prestamos/${encodeURIComponent(id)}`,
        { signal: control.signal }
      );
      if (!control.signal.aborted) setPrestamoSeleccionado(detalle);
    } catch (err) {
      if (!control.signal.aborted)
        setError(
          err instanceof Error ? err.message : 'No se pudo cargar el legajo.'
        );
    } finally {
      if (peticionDetalle.current === control) setCargandoDetalle(null);
    }
  }

  async function actualizarPrestamo() {
    if (!prestamoSeleccionado) return;
    const actualizado = await apiClient<Prestamo>(
      `/api/v1/prestamos/${encodeURIComponent(prestamoSeleccionado.id)}`
    );
    setPrestamoSeleccionado(actualizado);
    setResultado((previo) => {
      if (!previo) return previo;
      const cartera = previo.cartera.map((p) =>
        p.id === actualizado.id ? actualizado : p
      );
      return {
        ...previo,
        cartera,
        reporte: construirReporte(cartera, previo.filtros, undefined, previo.cuotasSociales),
        generado: new Date().toISOString()
      };
    });
    setPagina(1);
  }

  async function exportar() {
    if (!resultado || !reporte) return;
    setExportando(true);
    setError('');
    try {
      await descargarReporte(
        reporte,
        esPersonasInactivas ? { ...resultado.filtros, buscar: filtros.buscar.trim() } : resultado.filtros,
        resultado.generado
      );
    } catch {
      setError('No se pudo generar el Excel. Volvé a intentar la descarga.');
    } finally {
      setExportando(false);
    }
  }

  const esPersonasInactivas = filtros.tipo === 'personas-inactivas';
  const busquedaInactivas = esPersonasInactivas ? filtros.buscar.trim() : '';
  const tieneFiltrosInactivas = Boolean(busquedaInactivas || Object.values(filtrosInactivas).some(Boolean));
  const rangosInvalidos = RANGOS_PERSONAS_INACTIVAS.filter(({ desde, hasta }) =>
    filtrosInactivas[desde] && filtrosInactivas[hasta] && filtrosInactivas[desde] > filtrosInactivas[hasta]
  );
  const estadosInactivas = useMemo(() => resultado?.filtros.tipo === 'personas-inactivas'
    ? obtenerEstadosPersonasInactivas(resultado.reporte.filas)
    : [], [resultado]);
  const reporte = useMemo(() => {
    if (resultado?.filtros.tipo === 'personas-inactivas' && tieneFiltrosInactivas) {
      return construirReportePersonasInactivas(resultado.reporte.filas, busquedaInactivas, filtrosInactivas);
    }
    return resultado?.reporte;
  }, [resultado, busquedaInactivas, tieneFiltrosInactivas, filtrosInactivas]);
  const esPersonas = filtros.tipo === 'padron' || esPersonasInactivas;
  const otorgados = filtros.tipo === 'otorgados';
  const todoPeriodo = otorgados && filtros.todoPeriodo === true;
  const conceptoCaida = filtros.conceptoCaida ?? 'PRESTAMO';
  const esSoloCuotaSocialCaida = filtros.tipo === 'caida' && conceptoCaida === 'CUOTA_SOCIAL';
  const paginas = Math.max(1, Math.ceil((reporte?.filas.length ?? 0) / 50));
  if (filtros.tipo === 'revisar-cobrados' || filtros.tipo === 'cobranzas-oracle' || filtros.tipo === 'proyeccion-cuota-social' || filtros.tipo === 'presentaciones') return (
    <section className="reportes" aria-labelledby="reportes-titulo">
      <h2 id="reportes-titulo">Reportes de seguimiento y control</h2>
      <label className="reportes-selector">Tipo de reporte
        <select aria-label="Tipo de reporte" value={filtros.tipo} onChange={e => cambiar({ tipo: e.target.value as TipoReporte })}>
          {TIPOS_REPORTE.map((t, i) => <option key={t.id} value={t.id}>{`${String(i + 1).padStart(2, '0')} · ${t.titulo}`}</option>)}
        </select>
      </label>
      {filtros.tipo === 'presentaciones' && <PresentacionesReportePanel />}
      {filtros.tipo === 'proyeccion-cuota-social' && <ProyeccionCuotaSocialPanel />}
      {(filtros.tipo === 'revisar-cobrados' || filtros.tipo === 'cobranzas-oracle') && (
        <RevisarCobradosPanel
          key={filtros.tipo}
          periodoMovimiento={filtros.tipo === 'cobranzas-oracle' ? periodoOracle : undefined}
          abrirCobranzaAplicada={() => cambiar({ tipo: 'cobranzas-oracle' })}
        />
      )}
    </section>
  );
  return (
    <section className="reportes" aria-labelledby="reportes-titulo">
      <div className="reportes-encabezado">
        <div>
          <h2 id="reportes-titulo">Reportes de seguimiento y control</h2>
          <p>
            Consultá la cartera, abrí los legajos y gestioná las cuotas.
            Descargá los reportes completos en Excel.
          </p>
        </div>
        <span className="reportes-etiqueta">Seguimiento mensual</span>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void consultar(filtros);
        }}
        className="reportes-filtros"
      >
        <label className="reportes-selector">
          Tipo de reporte
          <select
            aria-label="Tipo de reporte"
            value={filtros.tipo}
            onChange={(e) =>
              cambiar({
                tipo: e.target.value as TipoReporte,
                ...(e.target.value === 'cobranzas'
                  ? { buscar: '', numeroPrestamo: '', estadoPrestamo: '' }
                  : {}),
                estadoCuota: '',
                filtroCuota: 'todas',
                numeroCuota: '',
                plazo: ''
              })
            }
          >
            {TIPOS_REPORTE.map((tipo, i) => (
              <option key={tipo.id} value={tipo.id}>
                {`${String(i + 1).padStart(2, '0')} · ${tipo.titulo}`}
              </option>
            ))}
          </select>
        </label>
        {filtros.tipo === 'caida' && (
          <label>
            Concepto
            <select
              aria-label="Concepto"
              value={conceptoCaida}
              onChange={(e) => {
                const valor = e.target.value as ConceptoCaida;
                cambiar({
                  conceptoCaida: valor,
                  ...(valor === 'CUOTA_SOCIAL'
                    ? {
                        numeroPrestamo: '',
                        estadoPrestamo: '',
                        filtroCuota: 'todas',
                        numeroCuota: ''
                      }
                    : {})
                });
              }}
            >
              {CONCEPTOS_CAIDA.map((op) => (
                <option key={op.value} value={op.value}>
                  {op.label}
                </option>
              ))}
            </select>
          </label>
        )}
        {otorgados && (
          <label className="reportes-check">
            <input
              type="checkbox"
              checked={todoPeriodo}
              onChange={(e) => cambiar({ todoPeriodo: e.target.checked })}
            />
            Todo el historial
          </label>
        )}
        {!esPersonas && !todoPeriodo && <><label>
          Mes de referencia
          <input
            type="month"
            aria-label="Mes de referencia"
            value={filtros.desde.slice(0, 7)}
            onChange={(e) => {
              const mes = e.target.value;
              if (!mes) return;
              const [anio, numeroMes] = mes.split('-').map(Number);
              const ultimoDia = new Date(
                Date.UTC(anio, numeroMes, 0)
              ).getUTCDate();
              cambiar({ desde: `${mes}-01`, hasta: `${mes}-${ultimoDia}` });
            }}
          />
        </label>
        <label>
          Desde
          <input
            type="date"
            required
            value={filtros.desde}
            onChange={(e) => cambiar({ desde: e.target.value })}
          />
        </label>
        <label>
          Hasta
          <input
            type="date"
            required
            value={filtros.hasta}
            onChange={(e) => cambiar({ hasta: e.target.value })}
          />
        </label>
        </>}
        <label className="reportes-busqueda">
          {esPersonasInactivas ? 'Buscar personas' : esPersonas ? 'Persona, documento o N° socio' : 'Asociado o préstamo'}
          <input
            type="search"
            placeholder={esPersonasInactivas ? 'Nombre, DNI, CUIL o N° socio…' : 'Nombre, documento o ID…'}
            value={filtros.buscar}
            onChange={(e) => {
              const buscar = e.target.value;
              if (esPersonasInactivas) {
                setFiltros((f) => ({ ...f, buscar }));
                setPagina(1);
              } else cambiar({ buscar });
            }}
          />
        </label>
        {esPersonasInactivas && <>
          <small id="personas-inactivas-filtros-ayuda" className="basis-full text-sm text-slate-600">
            Todos los filtros son opcionales. En cada rango podés usar solo «Fecha desde», solo «Fecha hasta» o ambas.
          </small>
          <label>
            Estado de la persona
            <select value={filtrosInactivas.estado} onChange={(e) => cambiarFiltrosInactivas({ estado: e.target.value })} disabled={!resultado}>
              <option value="">Todos los estados</option>
              {filtrosInactivas.estado && !estadosInactivas.some(([valor]) => valor === filtrosInactivas.estado) && (
                <option value={filtrosInactivas.estado}>Estado sin registros</option>
              )}
              {estadosInactivas.map(([valor, titulo]) => <option key={valor} value={valor}>{titulo}</option>)}
            </select>
          </label>
          {RANGOS_PERSONAS_INACTIVAS.map((rango) => {
            const invalido = rangosInvalidos.includes(rango);
            return (
              <fieldset key={rango.campo} className="min-w-0 flex-[1_1_290px]" aria-describedby="personas-inactivas-filtros-ayuda">
                <legend className="mb-1 text-sm font-semibold">{rango.titulo}</legend>
                <div className="grid grid-cols-2 gap-2">
                  {([['Desde', rango.desde], ['Hasta', rango.hasta]] as const).map(([limite, campo]) => (
                    <label key={campo}>
                      Fecha {limite.toLowerCase()}
                      <input
                        type="date"
                        aria-label={`${rango.titulo} ${limite.toLowerCase()}`}
                        aria-invalid={invalido || undefined}
                        aria-describedby={invalido ? 'personas-inactivas-fechas-error' : undefined}
                        value={filtrosInactivas[campo]}
                        onChange={(e) => cambiarFiltrosInactivas({ [campo]: e.target.value })}
                      />
                    </label>
                  ))}
                </div>
              </fieldset>
            );
          })}
          <button
            type="button"
            className="cursor-pointer rounded-md border border-slate-300 bg-white px-4 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50"
            disabled={!tieneFiltrosInactivas}
            onClick={() => {
              setFiltros((previos) => ({ ...previos, buscar: '' }));
              cambiarFiltrosInactivas(FILTROS_PERSONAS_INACTIVAS_VACIOS);
            }}
          >
            Limpiar filtros
          </button>
        </>}
        {!esPersonas && !esSoloCuotaSocialCaida && <label>
          N° préstamo
          <input
            type="number"
            min={1}
            step={1}
            placeholder="Ej: 237"
            value={filtros.numeroPrestamo}
            onChange={(e) => cambiar({ numeroPrestamo: e.target.value })}
          />
        </label>}
        {!esPersonas && !esSoloCuotaSocialCaida && <label>
          Estado del préstamo
          <select
            value={filtros.estadoPrestamo}
            onChange={(e) => cambiar({ estadoPrestamo: e.target.value })}
          >
            <option value="">Todos</option>
            <option value="ACTIVO">Activo</option>
            <option value="MORA">Mora</option>
            <option value="FINALIZADO">Finalizado</option>
            <option value="CANCELADO">Cancelado</option>
          </select>
        </label>}
        {(filtros.tipo === 'caida' || filtros.tipo === 'cobranzas') && (
          <label>
            Estado de la cuota
            <select
              value={filtros.estadoCuota}
              onChange={(e) => cambiar({ estadoCuota: e.target.value })}
            >
              <option value="">Todos</option>
              <option value="PENDIENTE">Pendiente</option>
              <option value="PAGADA">Pagada</option>
              <option value="VENCIDA">Vencida</option>
              {filtros.tipo === 'cobranzas' && <>
                <option value="PARCIAL">Parcial</option>
                <option value="CANCELADA">Cancelada</option>
              </>}
            </select>
          </label>
        )}
        {filtros.tipo === 'caida' && !esSoloCuotaSocialCaida && (
          <>
            <label>
              Cuota
              <select
                aria-label="Cuota"
                value={filtros.filtroCuota ?? 'todas'}
                onChange={(e) => {
                  const valor = e.target.value as FiltroCuotaCaida;
                  cambiar({
                    filtroCuota: valor,
                    numeroCuota: valor === 'especifica' ? filtros.numeroCuota ?? '' : ''
                  });
                }}
              >
                <option value="todas">Todas</option>
                <option value="primera">Primera cuota</option>
                <option value="ultima">Última cuota</option>
                <option value="especifica">Elegir cuota</option>
              </select>
            </label>
            {filtros.filtroCuota === 'especifica' && (
              <label>
                N° cuota
                <input
                  type="number"
                  min={1}
                  step={1}
                  required
                  placeholder="Ej: 3"
                  value={filtros.numeroCuota ?? ''}
                  onChange={(e) => cambiar({ numeroCuota: e.target.value })}
                />
              </label>
            )}
          </>
        )}
        {filtros.tipo === 'condiciones' && (
          <label>
            Plazo (meses)
            <input
              type="number"
              min="1"
              max="120"
              step="1"
              list="reportes-plazos"
              placeholder="Todos los plazos"
              value={filtros.plazo ?? ''}
              onChange={(e) => cambiar({ plazo: e.target.value })}
            />
            <datalist id="reportes-plazos">
              <option value="6" />
              <option value="12" />
            </datalist>
          </label>
        )}
        <button className="reportes-primario ml-auto" type="submit" disabled={cargando}>
          {cargando ? 'Consultando…' : esPersonasInactivas && resultado ? 'Actualizar listado' : 'Consultar reporte'}
        </button>
      </form>
      {filtros.tipo === 'cobranzas' && (
        <p className="reportes-ayuda">
          Estás consultando el Sistema Francés.{' '}
          <button type="button" className="underline text-blue-700" onClick={() => cambiar({ tipo: 'cobranzas-oracle' }, true)}>
            Consultar aplicados en Oracle con estas fechas
          </button>
        </p>
      )}
      {filtros.tipo === 'padron' && <PadronGestion onActualizado={() => void consultar(filtros)} />}
      {esPersonasInactivas && (
        <p className="reportes-ayuda">
          Base NUEVA · Altas más recientes primero. El Excel incluye todos los resultados que coinciden con los filtros.
        </p>
      )}
      {esPersonasInactivas && rangosInvalidos.length > 0 && (
        <div id="personas-inactivas-fechas-error" className="reportes-error" role="alert">
          Revisá los rangos ({rangosInvalidos.map(({ titulo }) => titulo.toLowerCase()).join(' y ')}). La fecha «Desde» debe ser anterior o igual a «Hasta».
        </div>
      )}
      {otorgados && (
        <p className="reportes-ayuda">
          Consultá todo el historial o desmarcá la opción para filtrar por fecha
          de otorgamiento. En “Ver detalle” podés consultar el legajo, cobrar
          cuotas y cancelar el préstamo.
        </p>
      )}
      {filtros.tipo === 'condiciones' && (
        <p className="reportes-ayuda">
          El período corresponde al otorgamiento. Consultá capital, tasas y
          totales por préstamo; debajo encontrarás el desglose completo de sus
          cuotas.
        </p>
      )}

      {error && (
        <div className="reportes-error" role="alert">
          {error}
        </div>
      )}
      {cargando && (
        <div className="reportes-vacio" role="status">
          {esPersonasInactivas
            ? 'Consultando personas inactivas en la base NUEVA…'
            : filtros.tipo === 'padron'
            ? 'Consultando el padrón…'
            : esSoloCuotaSocialCaida
            ? 'Consultando períodos reales de Cuota Social…'
            : `Consultando la cartera completa… ${progreso} préstamos recuperados.`}
        </div>
      )}
      {!cargando && !resultado && (
        <div className="reportes-vacio">
          {esPersonas ? 'Presioná “Consultar reporte” para recuperar las personas de SQL.' : 'Elegí el reporte y el período, y presioná “Consultar reporte”.'}
        </div>
      )}
      {!cargando && reporte && resultado && (!esPersonasInactivas || rangosInvalidos.length === 0) && (
        <>
          {reporte.advertencias.map((mensaje) => (
            <div key={mensaje} role="status" className="reportes-advertencia">
              {mensaje}
            </div>
          ))}
          <div className="reportes-resumen">
            {reporte.resumen.map((dato) => (
              <div key={dato.titulo}>
                <span>{dato.titulo}</span>
                <strong>
                  {dato.dinero
                    ? formatMoney(dato.valor)
                    : dato.valor.toLocaleString('es-AR')}
                </strong>
              </div>
            ))}
          </div>
          <div className="reportes-resultado">
            <div className="reportes-barra">
              <div>
                <h3>{reporte.titulo}</h3>
                <p aria-live={esPersonasInactivas ? 'polite' : undefined}>
                  {reporte.filas.length.toLocaleString('es-AR')} {reporte.filas.length === 1 ? 'registro' : 'registros'} ·
                  Generado el{' '}
                  {new Date(resultado.generado).toLocaleString('es-AR', {
                    timeZone: 'America/Argentina/Buenos_Aires'
                  })}
                </p>
              </div>
              <button
                type="button"
                className="reportes-excel"
                disabled={exportando || reporte.filas.length === 0}
                onClick={exportar}
              >
                {exportando ? 'Preparando Excel…' : 'Descargar Excel (.xlsx)'}
              </button>
            </div>
            <div
              className="reportes-tabla"
              tabIndex={0}
              aria-label="Resultados del reporte, desplazamiento horizontal"
            >
              <table>
                <thead>
                  <tr>
                    {reporte.columnas.map((c) => (
                      <th key={c.key} scope="col">
                        {c.titulo}
                      </th>
                    ))}
                    {otorgados && (
                      <th scope="col">
                        Acciones
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {reporte.filas
                    .slice((pagina - 1) * 50, pagina * 50)
                    .map((fila, i) => (
                      <tr key={String(fila.cuotaSocialId ?? `${fila.prestamo ?? 'fila'}-${fila.cuota ?? fila.periodo ?? ''}-${i}`)}>
                        {reporte.columnas.map((c) => (
                          <td
                            key={c.key}
                            className={
                              c.tipo === 'dinero' ||
                              c.tipo === 'numero' ||
                              c.tipo === 'porcentaje'
                                ? 'reportes-numerico'
                                : ''
                            }
                          >
                            {c.key === 'estado' ||
                            c.key === 'estadoPrestamo' ? (
                              <span
                                className={`reportes-estado reportes-estado-${String(fila[c.key]).toLowerCase()}`}
                              >
                                {mostrar(fila[c.key], c)}
                              </span>
                            ) : (
                              mostrar(fila[c.key], c)
                            )}
                          </td>
                        ))}
                        {otorgados && (
                          <td>
                            <button
                              type="button"
                              disabled={Boolean(cargandoDetalle)}
                              onClick={() =>
                                void verDetalle(String(fila.prestamo))
                              }
                            >
                              {cargandoDetalle === fila.prestamo
                                ? 'Cargando…'
                                : 'Ver detalle'}
                            </button>
                          </td>
                        )}
                      </tr>
                    ))}
                  {reporte.filas.length === 0 && (
                    <tr>
                      <td
                        colSpan={reporte.columnas.length + (otorgados ? 1 : 0)}
                        className="reportes-sin-datos"
                      >
                        No se encontraron registros con los filtros
                        seleccionados.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
            <div className="reportes-paginacion">
              <span>
                Página {pagina} de {paginas} · 50 registros por página. Excel
                incluye todos los resultados.
              </span>
              <div>
                <button
                  type="button"
                  disabled={pagina === 1}
                  onClick={() => setPagina((p) => p - 1)}
                >
                  Anterior
                </button>
                <button
                  type="button"
                  disabled={pagina >= paginas}
                  onClick={() => setPagina((p) => p + 1)}
                >
                  Siguiente
                </button>
              </div>
            </div>
          </div>
          {reporte.anexos?.map((tabla) => (
            <AnexoReporte
              key={`${resultado.generado}-${tabla.titulo}`}
              tabla={tabla}
            />
          ))}
          <aside className="reportes-notas">
            <h4>Criterios y disponibilidad de datos</h4>
            <ul>
              {reporte.notas.map((nota) => (
                <li key={nota}>{nota}</li>
              ))}
            </ul>
          </aside>
        </>
      )}
      <PrestamoDetalleModal
        key={prestamoSeleccionado?.id ?? 'sin-prestamo'}
        isOpen={Boolean(prestamoSeleccionado)}
        onClose={() => setPrestamoSeleccionado(null)}
        prestamo={prestamoSeleccionado}
        onActualizado={actualizarPrestamo}
      />
    </section>
  );
}
