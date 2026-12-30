import { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, apiClient, apiFetchRaw } from '../../services/api/client';
import { formatMoney } from '../../utils/formatters';
import { formatearFechaCobrado, reporteCobrados } from './revisarCobrados';
import type { Cobrado } from './revisarCobrados';
import type { Columna } from './reportes';

const URL_REPORTE = '/api/v1/reportes/revisar-cobrados';
const POR_PAGINA = 50;
const { columnas: columnasRendiciones, notas } = reporteCobrados([]);
const columnasContables: Columna[] = [
  { key: 'fecha_movimiento', titulo: 'Fecha contable', tipo: 'fecha-hora' },
  { key: 'dni', titulo: 'DNI' },
  { key: 'apellido', titulo: 'Apellido' },
  { key: 'nombre', titulo: 'Nombre' },
  { key: 'prestador', titulo: 'Prestador' },
  { key: 'idprestamo', titulo: 'Préstamo' },
  { key: 'idcuota', titulo: 'Cuota' },
  { key: 'periodohaber', titulo: 'Haber de la cuota' },
  { key: 'periodo_lote', titulo: 'Haber de la liquidación' },
  { key: 'propietario', titulo: 'Propietario' },
  { key: 'tipo_operacion', titulo: 'Tipo de operación' },
  { key: 'tipo_cobro', titulo: 'Tipo de cobro' },
  { key: 'fuente_cobro', titulo: 'Movimiento' },
  { key: 'banco', titulo: 'Canal' },
  { key: 'importe_cuota_centavos', titulo: 'Importe de la cuota', tipo: 'dinero' },
  { key: 'importe_aplicado_centavos', titulo: 'Importe aplicado', tipo: 'dinero' },
  { key: 'capital_centavos', titulo: 'Capital', tipo: 'dinero' },
  { key: 'interes_centavos', titulo: 'Interés', tipo: 'dinero' },
  { key: 'iva_centavos', titulo: 'IVA', tipo: 'dinero' },
  { key: 'ajuste_centavos', titulo: 'Ajuste', tipo: 'dinero' },
  { key: 'recargo_centavos', titulo: 'Recargo adm.', tipo: 'dinero' },
  { key: 'id_movimiento', titulo: 'ID asiento' },
];
type ModoConsulta = 'cobrados' | 'aplicados';
type OpcionCatalogo = { id: number; nombre: string };

interface ResumenLista {
  lista: string;
  registros: number;
  cobrado: number;
  registros_aplicados: number;
  registros_procesados_sin_asiento?: number;
  cuotas_revertidas: number;
  movimientos_reversion_sin_atribuir: number;
  registros_sin_importe_individual: number;
  estado_imputacion: string;
}
interface ListaPendiente {
  lista: string;
  periodohaber: string;
  fechageneracion: string;
  registros: number;
  presentado_centavos: number;
  estado_respuesta: string;
}
interface RegistroPendiente extends Omit<ListaPendiente, 'registros'> {
  id_registro: number;
  idprestamo: number;
  idcuota: number;
  tipo_prestamo: string;
  dni: string | null;
  numero_cuenta: string | null;
  tipo_producto: string | null;
  plan_producto: string | null;
  resultado_presentacion: string | null;
}
interface DatosCobrados {
  estado: 'lista';
  modo: ModoConsulta;
  incluir_cuota_social: boolean;
  filas: Cobrado[];
  cantidad_listas: number;
  registros: number;
  registros_detalle: number;
  cobrado: number;
  cuota_social: number;
  registros_sin_desglose_cs: number;
  registros_aplicados: number;
  listas_aplicadas: number;
  movimientos: number;
  aplicado: number | null;
  importe_cuota?: number | null;
  movimientos_revertidos: number;
  cuotas_revertidas: number;
  movimientos_reversion_sin_atribuir: number;
  sin_importe_individual: number;
  listas?: ResumenLista[];
  pendientes?: ListaPendiente[];
  filas_pendientes?: RegistroPendiente[];
  facturacion?: { estado_facturacion: string; registros: number; cobrado: number }[];
}

function ResumenFacturacion({ grupos, exportar, ocupado, exportando }: {
  grupos: NonNullable<DatosCobrados['facturacion']>;
  exportar: () => Promise<void>;
  ocupado: boolean;
  exportando: boolean;
}) {
  const total = grupos.reduce((suma, grupo) => suma + grupo.registros, 0);
  return <section className="reportes-resultado mt-5" aria-label="Resumen de facturación">
    <div className="reportes-barra">
      <h3>Resumen de facturación</h3>
      <span className="text-sm text-slate-600">{total.toLocaleString('es-AR')} registros en el detalle filtrado</span>
    </div>
    <div className="reportes-tabla" tabIndex={0}>
      <table>
        <thead><tr>
          <th scope="col">Estado del comprobante AFIP</th>
          <th scope="col">Registros</th>
          <th scope="col">% del total</th>
          <th scope="col">Importe cobrado</th>
        </tr></thead>
        <tbody>{grupos.map(fila => <tr key={fila.estado_facturacion}>
          <td>{fila.estado_facturacion}</td>
          <td>{fila.registros.toLocaleString('es-AR')}</td>
          <td>{total ? (fila.registros / total).toLocaleString('es-AR', { style: 'percent', maximumFractionDigits: 1 }) : '—'}</td>
          <td>{formatMoney(fila.cobrado)}</td>
        </tr>)}
          {!total && <tr><td colSpan={4}>Sin cobros para los filtros aplicados.</td></tr>}
        </tbody>
      </table>
    </div>
    <div className="reportes-barra">
      <p className="text-sm text-slate-600">
        El reporte busca el par de IDs del cobro contable en <code>SC_FE_FACTURA_ORIGEN</code>.
        Si el cobro contable queda sin identificar, su facturación queda por verificar.
      </p>
      <button type="button" className="reportes-excel" disabled={ocupado || !total} onClick={() => void exportar()}>
        {exportando ? 'Preparando Excel…' : 'Descargar reporte de facturación (.xlsx)'}
      </button>
    </div>
  </section>;
}

async function esperarResultado<T extends { estado: string }>(url: string, signal: AbortSignal): Promise<T> {
  for (;;) {
    const datos = await apiClient<T>(url, { signal, cache: 'no-store' });
    if (datos.estado !== 'procesando') return datos;
    await new Promise<void>(resolve => window.setTimeout(resolve, 3000));
    signal.throwIfAborted();
  }
}

function mensajeConsulta(error: unknown, alternativo: string) {
  if (error instanceof ApiError && error.status === 401) {
    return 'La sesión de CoopYa venció o no pudo validarse. Volvé a abrir Préstamos desde CoopYa.';
  }
  return error instanceof Error ? error.message : alternativo;
}

function Paginacion({ pagina, paginas, ocupado, cambiar, detalle }: {
  pagina: number; paginas: number; ocupado?: boolean; cambiar: (n: number) => void; detalle?: boolean;
}) {
  return (
    <div className="reportes-paginacion">
      <span>Página {pagina} de {paginas}.{detalle && ' Excel incluye todos los resultados.'}</span>
      <div>
        <button type="button" disabled={ocupado || pagina === 1} onClick={() => cambiar(pagina - 1)}>Anterior</button>
        <button type="button" disabled={ocupado || pagina >= paginas} onClick={() => cambiar(pagina + 1)}>Siguiente</button>
      </div>
    </div>
  );
}

export function RevisarCobradosPanel({ periodoMovimiento, abrirCobranzaAplicada }: {
  periodoMovimiento?: { desde: string; hasta: string };
  abrirCobranzaAplicada: () => void;
}) {
  const porMovimiento = Boolean(periodoMovimiento);
  const columnas = porMovimiento ? columnasContables : columnasRendiciones;
  const [filtros, setFiltros] = useState({
    periodo_haber: '', fecha_desde: periodoMovimiento?.desde ?? '', fecha_hasta: periodoMovimiento?.hasta ?? '',
    tipo_prestamo: '', banco: '', solo_reversiones: false,
    incluir_cuota_social: true, prestador: '', tipo_cobro: '', estado_cuota: '',
  });
  const [tipos, setTipos] = useState<string[]>([]);
  const [cargandoTipos, setCargandoTipos] = useState(true);
  const [errorTipos, setErrorTipos] = useState('');
  const [bancos, setBancos] = useState<{ id: number; nombre: string }[]>([]);
  const [errorBancos, setErrorBancos] = useState('');
  const [catalogosLiquidacion, setCatalogosLiquidacion] = useState<{ prestadores: OpcionCatalogo[]; tiposCobro: OpcionCatalogo[] }>({
    prestadores: [], tiposCobro: [],
  });
  const [errorLiquidacion, setErrorLiquidacion] = useState('');
  const [intentoTipos, setIntentoTipos] = useState(0);
  const [resultado, setResultado] = useState<DatosCobrados | null>(null);
  const modo: ModoConsulta = porMovimiento ? 'aplicados' : 'cobrados';
  const [consultaId, setConsultaId] = useState('');
  const [listas, setListas] = useState<ResumenLista[]>([]);
  const [pendientes, setPendientes] = useState<ListaPendiente[]>([]);
  const [lista, setLista] = useState('');
  const [pagina, setPagina] = useState(1);
  const [paginaListas, setPaginaListas] = useState(1);
  const [paginaPendientes, setPaginaPendientes] = useState(1);
  const [paginaDetallePendiente, setPaginaDetallePendiente] = useState(1);
  const [cargando, setCargando] = useState(false);
  const [cargandoPagina, setCargandoPagina] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [error, setError] = useState('');
  const peticion = useRef<AbortController | null>(null);
  const peticionExcel = useRef<AbortController | null>(null);

  useEffect(() => {
    const control = new AbortController();
    setErrorTipos('');
    setErrorBancos('');
    setErrorLiquidacion('');
    setCargandoTipos(true);
    const queryCatalogo = porMovimiento ? '?contable=true' : '';
    apiClient<string[]>(`${URL_REPORTE}/tipos${queryCatalogo}`, { signal: control.signal, cache: 'no-store' })
      .then(datos => { if (!control.signal.aborted) setTipos(datos); })
      .catch(err => { if (!control.signal.aborted) setErrorTipos(mensajeConsulta(err, 'No se pudieron cargar los tipos.')); })
      .finally(() => { if (!control.signal.aborted) setCargandoTipos(false); });
    apiClient<{ id: number; nombre: string }[]>(`${URL_REPORTE}/bancos${queryCatalogo}`, { signal: control.signal, cache: 'no-store' })
      .then(datos => { if (!control.signal.aborted) setBancos(datos); })
      .catch(err => { if (!control.signal.aborted) setErrorBancos(mensajeConsulta(err, 'No se pudieron cargar los bancos.')); });
    const opciones = { signal: control.signal, cache: 'no-store' } as const;
    apiClient<OpcionCatalogo[]>(`${URL_REPORTE}/prestadores`, opciones)
      .then(prestadores => {
        if (!control.signal.aborted) setCatalogosLiquidacion(datos => ({ ...datos, prestadores }));
      })
      .catch(err => {
        if (!control.signal.aborted) setErrorLiquidacion(mensajeConsulta(err, 'No se pudieron cargar los prestadores.'));
      });
    if (porMovimiento) {
      apiClient<OpcionCatalogo[]>(`${URL_REPORTE}/tipos-cobro`, opciones)
        .then(tiposCobro => {
          if (!control.signal.aborted) setCatalogosLiquidacion(datos => ({ ...datos, tiposCobro }));
        })
        .catch(err => {
          if (!control.signal.aborted) setErrorLiquidacion(mensajeConsulta(err, 'No se pudieron cargar los tipos de cobro.'));
        });
    }
    return () => control.abort();
  }, [intentoTipos, porMovimiento]);
  useEffect(() => () => {
    peticion.current?.abort();
    peticionExcel.current?.abort();
  }, []);

  const listasVisibles = useMemo(() => lista ? listas.filter(l => l.lista === lista) : listas, [listas, lista]);
  const pendientesVisibles = useMemo(() => lista ? pendientes.filter(p => p.lista === lista) : pendientes, [pendientes, lista]);
  const opcionesLista = useMemo(() => {
    const opciones = new Set([...listas, ...pendientes].map(l => l.lista));
    return [...opciones].sort().map(nombre => <option key={nombre} value={nombre}>{nombre}</option>);
  }, [listas, pendientes]);
  const esAplicados = porMovimiento;
  const incluyeCuotaSocial = resultado?.incluir_cuota_social ?? true;
  const tituloCobrado = incluyeCuotaSocial ? 'Total cobrado confirmado' : 'Cobrado menos cuota social verificada';
  const registrosDetalle = resultado?.registros_detalle ?? (esAplicados ? resultado?.registros_aplicados : resultado?.registros) ?? 0;
  const paginas = Math.max(1, Math.ceil(registrosDetalle / POR_PAGINA));
  const paginasListas = Math.max(1, Math.ceil(listasVisibles.length / POR_PAGINA));
  const paginasPendientes = Math.max(1, Math.ceil(pendientesVisibles.length / POR_PAGINA));
  const registrosSinConfirmacion = pendientesVisibles.reduce((total, fila) => total + fila.registros, 0);
  const importeSinConfirmacion = pendientesVisibles.reduce((total, fila) => total + fila.presentado_centavos, 0);
  const paginasDetallePendiente = Math.max(1, Math.ceil(registrosSinConfirmacion / POR_PAGINA));
  const filtrosBloqueados = cargandoPagina || exportando;
  const ocupado = cargando || filtrosBloqueados;
  const [anio, mes, dia] = filtros.fecha_desde.split('-').map(Number);
  const mesDesde = filtros.fecha_desde.slice(0, 7);
  const ultimoDia = new Date(Date.UTC(anio, mes, 0)).getUTCDate();
  const haberDelRango = !filtros.periodo_haber && anio >= 1900 && dia === 1 &&
    filtros.fecha_hasta === `${mesDesde}-${ultimoDia}` ? mesDesde.replace('-', '') : '';

  function limpiarResultado() {
    setResultado(null);
    setConsultaId('');
    setListas([]);
    setPendientes([]);
    setLista('');
    setPagina(1);
    setPaginaListas(1);
    setPaginaPendientes(1);
    setPaginaDetallePendiente(1);
    setError('');
  }

  function cambiar(cambio: Partial<typeof filtros>) {
    if (cargando) {
      peticion.current?.abort();
      setCargando(false);
    }
    setFiltros(prev => ({ ...prev, ...cambio }));
    limpiarResultado();
  }

  async function consultar(filtrosConsulta = filtros) {
    if (filtrosBloqueados) return;
    peticion.current?.abort();
    const control = new AbortController();
    peticion.current = control;
    limpiarResultado();
    setCargando(true);
    try {
      const { id } = await apiClient<{ id: string }>(URL_REPORTE, {
        method: 'POST', signal: control.signal,
        body: JSON.stringify({
          modo,
          solo_reversiones: filtrosConsulta.solo_reversiones,
          incluir_cuota_social: filtrosConsulta.incluir_cuota_social,
          periodo_haber: filtrosConsulta.periodo_haber || null,
          prestador_id: filtrosConsulta.prestador ? Number(filtrosConsulta.prestador) : null,
          ...(porMovimiento
            ? {
              liquidacion: true,
              movimiento_desde: filtrosConsulta.fecha_desde || null,
              movimiento_hasta: filtrosConsulta.fecha_hasta || null,
              tipo_cobro_id: filtrosConsulta.tipo_cobro ? Number(filtrosConsulta.tipo_cobro) : null,
              estado_cuota: filtrosConsulta.estado_cuota ? Number(filtrosConsulta.estado_cuota) : null,
            }
            : { fecha_desde: filtrosConsulta.fecha_desde || null, fecha_hasta: filtrosConsulta.fecha_hasta || null }),
          tipo_prestamo: filtrosConsulta.tipo_prestamo || null,
          banco_id: filtrosConsulta.banco === '' ? null : Number(filtrosConsulta.banco),
        }),
      });
      const datos = await esperarResultado<DatosCobrados>(`${URL_REPORTE}/consultas/${id}?incluir_listas=true`, control.signal);
      if (control.signal.aborted) return;
      setConsultaId(id);
      setResultado(datos);
      setListas(datos.listas ?? []);
      setPendientes(datos.pendientes ?? []);
    } catch (err) {
      if (!control.signal.aborted) setError(mensajeConsulta(err, 'No se pudo consultar Oracle.'));
    } finally {
      if (!control.signal.aborted) setCargando(false);
    }
  }

  async function cargarPagina(nuevaPagina: number, nuevaLista = lista, nuevaPaginaPendiente = paginaDetallePendiente) {
    if (!consultaId || ocupado) return;
    const control = new AbortController();
    peticion.current = control;
    const paginaPendiente = nuevaLista === lista ? nuevaPaginaPendiente : 1;
    const params = new URLSearchParams({ pagina: String(nuevaPagina), pagina_pendiente: String(paginaPendiente) });
    if (nuevaLista) params.set('lista', nuevaLista);
    setCargandoPagina(true);
    setError('');
    try {
      const datos = await apiClient<DatosCobrados>(`${URL_REPORTE}/consultas/${consultaId}?${params}`, { signal: control.signal, cache: 'no-store' });
      if (control.signal.aborted) return;
      setResultado(datos);
      setPagina(nuevaPagina);
      setPaginaDetallePendiente(paginaPendiente);
      setLista(nuevaLista);
      if (nuevaLista !== lista) {
        setPaginaListas(1);
        setPaginaPendientes(1);
      }
    } catch (err) {
      if (!control.signal.aborted) setError(mensajeConsulta(err, 'No se pudo cargar la página.'));
    } finally {
      if (!control.signal.aborted) setCargandoPagina(false);
    }
  }

  async function exportar() {
    if (!consultaId || ocupado) return;
    const control = new AbortController();
    peticionExcel.current = control;
    const params = new URLSearchParams();
    if (lista) params.set('lista', lista);
    const url = `${URL_REPORTE}/consultas/${consultaId}/excel`;
    setExportando(true);
    setError('');
    try {
      await apiClient(`${url}?${params}`, { method: 'POST', signal: control.signal });
      await esperarResultado(`${url}?${params}`, control.signal);
      params.set('descargar', 'true');
      const respuesta = await apiFetchRaw(`${url}?${params}`, { signal: control.signal, cache: 'no-store' });
      const blob = await respuesta.blob();
      control.signal.throwIfAborted();
      const href = URL.createObjectURL(blob);
      const enlace = document.createElement('a');
      enlace.href = href;
      enlace.download = esAplicados ? 'revisar-aplicados.xlsx' : 'revisar-cobrados.xlsx';
      document.body.appendChild(enlace);
      enlace.click();
      enlace.remove();
      window.setTimeout(() => URL.revokeObjectURL(href), 1000);
    } catch (err) {
      if (!control.signal.aborted) setError(mensajeConsulta(err, 'No se pudo generar el Excel.'));
    } finally {
      if (!control.signal.aborted) setExportando(false);
    }
  }

  return <>
    <h3>{porMovimiento ? 'Cobranzas aplicadas · Oracle' : 'Revisar cobrados · base histórica Oracle'}</h3>
    {porMovimiento ? <>
      <p className="reportes-ayuda">El haber te dice a qué mes corresponde el descuento. La fecha de movimiento te dice cuándo se registró el cobro. Por ejemplo, un descuento del haber de agosto puede quedar registrado en septiembre.</p>
      <p className="reportes-ayuda">Todos los filtros son opcionales. Si los dejás vacíos, la consulta abarca todo el historial. Para ver solo el haber de agosto, poné 202508. Podés completar «Desde», «Hasta» o ambas para acotar por fecha de movimiento. El total aplicado suma lo que se registró como cobrado y el importe de la cuota muestra cuánto valía cada cuota.</p>
    </> : <p className="reportes-ayuda">Todos los filtros son opcionales. Dejá vacías las fechas de generación para incluir todas las listas del período haber, aunque se hayan generado en otro mes.</p>}
    <form className="reportes-filtros" onSubmit={e => {
      e.preventDefault();
      void consultar();
    }}>
      <label>{porMovimiento ? 'Haber de la liquidación (AAAAMM)' : 'Período haber (AAAAMM)'}
        <input disabled={filtrosBloqueados} inputMode="numeric" pattern="[0-9]{4}(0[1-9]|1[0-2])" maxLength={6} placeholder="Ej. 202611" value={filtros.periodo_haber} onChange={e => cambiar({ periodo_haber: e.target.value })} />
      </label>
      <label>{porMovimiento ? 'Movimiento desde' : 'Desde (generación)'}
        <input disabled={filtrosBloqueados} type="date" max={filtros.fecha_hasta || undefined} value={filtros.fecha_desde} onChange={e => cambiar({ fecha_desde: e.target.value })} />
      </label>
      <label>{porMovimiento ? 'Movimiento hasta (inclusive)' : 'Hasta (generación, inclusive)'}
        <input disabled={filtrosBloqueados} type="date" min={filtros.fecha_desde || undefined} value={filtros.fecha_hasta} onChange={e => cambiar({ fecha_hasta: e.target.value })} />
      </label>
      <label>Banco / canal
        <select disabled={filtrosBloqueados} value={filtros.banco} onChange={e => cambiar({ banco: e.target.value })}>
          <option value="">Todos los bancos</option>
          {bancos.map(b => <option key={b.id} value={b.id}>{b.nombre}</option>)}
        </select>
      </label>
      <label>Tipo de préstamo
        <select disabled={filtrosBloqueados} aria-busy={cargandoTipos} value={filtros.tipo_prestamo} onChange={e => cambiar({ tipo_prestamo: e.target.value })}>
          <option value="">Todos los tipos</option>
          {tipos.map(tipo => <option key={tipo} value={tipo}>{tipo}</option>)}
          {cargandoTipos && <option disabled>Cargando tipos…</option>}
        </select>
      </label>
        <label>Prestador
          <select disabled={filtrosBloqueados} value={filtros.prestador} onChange={e => cambiar({ prestador: e.target.value })}>
            <option value="">Todos los prestadores</option>
            {catalogosLiquidacion.prestadores.map(p => <option key={p.id} value={p.id}>{p.nombre}</option>)}
          </select>
        </label>
      {porMovimiento && <>
        <label>Tipo de cobro
          <select disabled={filtrosBloqueados} value={filtros.tipo_cobro} onChange={e => cambiar({ tipo_cobro: e.target.value })}>
            <option value="">Todos los tipos de cobro</option>
            {catalogosLiquidacion.tiposCobro.map(t => <option key={t.id} value={t.id}>{t.nombre}</option>)}
          </select>
        </label>
        <label>Estado de la cuota
          <select disabled={filtrosBloqueados} value={filtros.estado_cuota} onChange={e => cambiar({ estado_cuota: e.target.value })}>
            <option value="">Todas las cuotas</option>
            <option value="1">Propia</option>
            <option value="2">Vendida</option>
          </select>
        </label>
      </>}
      <div className="flex flex-wrap gap-2">
        <button className="reportes-primario" type="submit" disabled={ocupado}>{porMovimiento ? 'Consultar aplicados' : 'Consultar cobrados'}</button>
        {porMovimiento && (filtros.fecha_desde || filtros.fecha_hasta) && (
          <button type="button" className="underline text-blue-700" disabled={filtrosBloqueados} onClick={() => cambiar({ fecha_desde: '', fecha_hasta: '' })}>Limpiar fechas</button>
        )}
        {!porMovimiento && <button type="button" className="underline text-blue-700" onClick={abrirCobranzaAplicada}>Ir a Cobranza aplicada</button>}
      </div>
      {!porMovimiento && <div className="basis-full grid grid-cols-1 gap-x-6 md:grid-cols-[max-content_max-content]">
        <label className="reportes-check">
          <input type="checkbox" checked={filtros.incluir_cuota_social} disabled={filtrosBloqueados} onChange={e => cambiar({ incluir_cuota_social: e.target.checked })} />
          Incluir cuota social en el monto cobrado
        </label>
        <label className="reportes-check">
          <input type="checkbox" checked={filtros.solo_reversiones} disabled={filtrosBloqueados} onChange={e => cambiar({ solo_reversiones: e.target.checked })} />
          Mostrar solo reversiones del mismo mes en el detalle
        </label>
      </div>}
    </form>
    {!porMovimiento && haberDelRango && <p className="reportes-ayuda">
      El rango actual filtra por fecha de generación.{' '}
      <button type="button" className="underline text-blue-700" disabled={filtrosBloqueados} onClick={() => {
        const porHaber = { ...filtros, periodo_haber: haberDelRango, fecha_desde: '', fecha_hasta: '' };
        setFiltros(porHaber);
        void consultar(porHaber);
      }}>Consultar haber {haberDelRango} completo</button>
    </p>}
    {errorTipos && <div className="reportes-advertencia" role="status">No se pudo cargar el catálogo de tipos. {errorTipos} <button type="button" onClick={() => setIntentoTipos(n => n + 1)}>Reintentar catálogo</button></div>}
    {errorBancos && <div className="reportes-advertencia" role="status">No se pudo cargar el catálogo de bancos. {errorBancos} <button type="button" onClick={() => setIntentoTipos(n => n + 1)}>Reintentar catálogo</button></div>}
    {errorLiquidacion && <div className="reportes-advertencia" role="status">{errorLiquidacion} <button type="button" onClick={() => setIntentoTipos(n => n + 1)}>Reintentar catálogo</button></div>}
    {error && <div className="reportes-error" role="alert">{error}</div>}
    {cargando && <p role="status">Consultando {modo} en Oracle. El histórico completo puede tardar unos minutos.</p>}
    {resultado && <>
      <div className="reportes-resumen" aria-label={esAplicados ? 'Resumen de aplicados' : 'Resumen de cobrados'}>
        {porMovimiento ? <>
          <div><span>Movimientos aplicados</span><strong>{resultado.movimientos.toLocaleString('es-AR')}</strong></div>
          <div><span>Total aplicado</span><strong>{formatMoney(resultado.aplicado ?? 0)}</strong></div>
          <div><span>Total importe de las cuotas</span><strong>{formatMoney(resultado.importe_cuota ?? 0)}</strong></div>
        </> : <>
          <div><span>Registros cobrados</span><strong>{resultado.registros.toLocaleString('es-AR')}</strong></div>
          <div><span>Listas con cobros</span><strong>{resultado.cantidad_listas.toLocaleString('es-AR')}</strong></div>
        </>}
        {!porMovimiento && <div><span>{tituloCobrado}</span><strong>{formatMoney(resultado.cobrado)}</strong></div>}
        {registrosSinConfirmacion > 0 && <>
          <div><span>Registros sin confirmación</span><strong>{registrosSinConfirmacion.toLocaleString('es-AR')}</strong></div>
          <div><span>Importe presentado sin confirmación</span><strong>{formatMoney(importeSinConfirmacion)}</strong></div>
        </>}
      </div>
      {resultado.cuota_social != null && resultado.cuota_social > 0 && <p className="reportes-ayuda">
        Cuota social verificada {incluyeCuotaSocial ? 'incluida' : 'descontada'} · {formatMoney(resultado.cuota_social)}.
      </p>}
      {!incluyeCuotaSocial && resultado.registros_sin_desglose_cs > 0 && <p className="reportes-ayuda">
        Registros con cuota social sin verificar · {resultado.registros_sin_desglose_cs.toLocaleString('es-AR')}. Conservan su importe cobrado original.
      </p>}
      {resultado.movimientos_revertidos > 0 && <p className="reportes-ayuda">
        Movimientos afectados por reversiones del mismo mes · {resultado.movimientos_revertidos.toLocaleString('es-AR')}.
      </p>}
      {resultado.movimientos_reversion_sin_atribuir > 0 && <p className="reportes-advertencia" role="status">
        Movimientos con impagos por revisar · {resultado.movimientos_reversion_sin_atribuir.toLocaleString('es-AR')}.
      </p>}
      {esAplicados && resultado.sin_importe_individual > 0 && <p className="reportes-ayuda">
        El importe aplicado queda sin desglosar en {resultado.sin_importe_individual.toLocaleString('es-AR')} de los registros. Cada asiento se suma una sola vez.
      </p>}
      <div className="reportes-barra">
        <label>{porMovimiento ? 'Lote de cobro (opcional)' : 'Lista recuperada (opcional)'}
          <select value={lista} disabled={ocupado} onChange={e => void cargarPagina(1, e.target.value)}>
            <option value="">{porMovimiento ? 'Todos los lotes' : 'Todas las listas recuperadas'}</option>{opcionesLista}
          </select>
        </label>
        <button type="button" className="reportes-excel" disabled={ocupado || (!resultado.registros && !pendientesVisibles.length)} onClick={() => void exportar()}>{exportando ? 'Preparando Excel…' : 'Descargar Excel (.xlsx)'}</button>
      </div>
      {!porMovimiento && pendientesVisibles.length > 0 && <section className="reportes-resultado mb-5" aria-labelledby="cobrados-presentaciones">
        <div className="reportes-barra">
          <div>
            <h3 id="cobrados-presentaciones">Presentaciones sin estado de cobro</h3>
            <p>Oracle registra el importe presentado. La acreditación de estos registros sigue sin confirmar.</p>
          </div>
        </div>
        <div className="reportes-tabla" tabIndex={0}>
          <table>
            <thead><tr><th scope="col">Lista</th><th scope="col">Período haber</th><th scope="col">Generación</th><th scope="col">Registros</th><th scope="col">Importe presentado</th><th scope="col">Estado de la respuesta</th></tr></thead>
            <tbody>{pendientesVisibles.slice((paginaPendientes - 1) * POR_PAGINA, paginaPendientes * POR_PAGINA).map(p =>
              <tr key={p.lista}>
                <td><button type="button" className="cursor-pointer border-0 bg-transparent p-0 text-left font-semibold text-blue-700 underline" disabled={ocupado} onClick={() => void cargarPagina(1, p.lista)}>{p.lista}</button></td>
                <td>{p.periodohaber}</td><td>{formatearFechaCobrado(p.fechageneracion)}</td><td>{p.registros}</td>
                <td>{formatMoney(p.presentado_centavos)}</td><td>{p.estado_respuesta}</td>
              </tr>
            )}</tbody>
          </table>
        </div>
        {paginasPendientes > 1 && <Paginacion pagina={paginaPendientes} paginas={paginasPendientes} cambiar={setPaginaPendientes} />}
        <details className="border-t border-slate-200" open={!registrosDetalle}>
          <summary className="cursor-pointer px-5 py-4 font-semibold">Detalle de registros sin confirmación</summary>
          <div className="reportes-tabla" tabIndex={0} aria-label="Detalle de presentaciones" aria-busy={cargandoPagina}>
            <table>
              <thead><tr>
                <th scope="col">DNI</th><th scope="col">N.º de cuenta</th><th scope="col">ID préstamo</th>
                <th scope="col">Tipo de producto</th><th scope="col">Plan del producto</th><th scope="col">Tipo de préstamo</th>
                <th scope="col">Lista</th><th scope="col">ID registro</th><th scope="col">Cuota</th>
                <th scope="col">Período haber</th><th scope="col">Generación</th><th scope="col">Importe presentado</th>
              </tr></thead>
              <tbody>{resultado.filas_pendientes?.map(p => <tr key={`${p.lista}-${p.id_registro}`}>
                <td>{p.dni ?? 'No disponible'}</td><td>{p.numero_cuenta ?? 'No disponible'}</td><td>{p.idprestamo}</td>
                <td>{p.tipo_producto ?? 'No disponible'}</td><td>{p.plan_producto ?? 'No disponible'}</td><td>{p.tipo_prestamo}</td>
                <td>{p.lista}</td><td>{p.id_registro}</td><td>{p.idcuota}</td><td>{p.periodohaber}</td>
                <td>{formatearFechaCobrado(p.fechageneracion)}</td><td>{formatMoney(p.presentado_centavos)}</td>
              </tr>)}</tbody>
            </table>
          </div>
          {paginasDetallePendiente > 1 && <Paginacion pagina={paginaDetallePendiente} paginas={paginasDetallePendiente} ocupado={ocupado} cambiar={n => void cargarPagina(pagina, lista, n)} detalle />}
        </details>
      </section>}
      <div className={porMovimiento ? undefined : 'grid grid-cols-1 xl:grid-cols-[minmax(0,1fr)_340px] gap-5 items-start'}>
        <div className="reportes-resultado min-w-0">
          <div className="reportes-barra"><h3>Detalle de {resultado.modo} · {registrosDetalle.toLocaleString('es-AR')} registros</h3></div>
          <div className="reportes-tabla" tabIndex={0} aria-label={esAplicados ? 'Detalle de aplicados' : 'Detalle de cobrados'} aria-busy={cargandoPagina}>
            <table>
              <thead><tr>{columnas.map(c => <th key={c.key} scope="col">{
                c.key === 'importe_cobrado_centavos' && !incluyeCuotaSocial ? tituloCobrado : c.titulo
              }</th>)}</tr></thead>
              <tbody>
                {resultado.filas.map((f, i) => <tr key={`${pagina}-${i}`}>{columnas.map(c => {
                  if (c.key === 'reversiones_mes') {
                    if (f.id_movimiento == null) return <td key={c.key}>Reversión sin verificar</td>;
                    if (!f.reversiones_mes) return <td key={c.key}>Sin reversión vinculada</td>;
                    const sinAtribuir = f.reversiones_sin_atribuir ?? 0;
                    const atribuibles = f.reversiones_mes - sinAtribuir;
                    return <td key={c.key}>
                      {atribuibles > 0 && <span className="reportes-estado bg-red-50 text-red-800">Reversiones verificadas · {atribuibles}</span>}
                      {sinAtribuir > 0 && <p>Impagos sin atribuir · {sinAtribuir}</p>}
                    </td>;
                  }
                  if (c.key === 'comprobante_afip') return <td key={c.key}>{f.comprobante_afip ?? 'no encontrado'}</td>;
                  const valor = f[c.key as keyof Cobrado];
                  let contenido = valor == null || valor === '' ? 'No disponible' : String(valor);
                  if (valor != null && valor !== '') {
                    if (c.tipo === 'dinero') contenido = formatMoney(Number(valor));
                    if (c.tipo === 'fecha-hora') contenido = formatearFechaCobrado(String(valor));
                  }
                  return <td key={c.key}>{contenido}</td>;
                })}</tr>)}
                {!resultado.filas.length && <tr><td colSpan={columnas.length} className="reportes-sin-datos">{
                  filtros.solo_reversiones
                    ? 'No se encontraron reversiones del mismo mes con estos filtros.'
                    : esAplicados ? 'No se encontraron cobranzas aplicadas con estos filtros.' : 'No se encontraron cobros con estos filtros.'
                }</td></tr>}
              </tbody>
            </table>
          </div>
          {registrosDetalle > 0 && <Paginacion pagina={pagina} paginas={paginas} ocupado={ocupado} cambiar={n => void cargarPagina(n)} detalle />}
        </div>
        {!porMovimiento && listasVisibles.length > 0 && <aside className="reportes-resultado min-w-0" aria-label="Estado por lista con cobros">
          <div className="reportes-barra">
            <div>
              <h3>Estado por lista con cobros</h3>
              {!incluyeCuotaSocial && <p>El cobrado descuenta la cuota social verificada.</p>}
              {resultado.cuotas_revertidas != null && <p>
                Cuotas únicas con reversión verificada · <strong>{resultado.cuotas_revertidas.toLocaleString('es-AR')}</strong>
              </p>}
            </div>
          </div>
          <div className="reportes-tabla" tabIndex={0}>
            <table>
              <thead><tr><th scope="col">Lista / Cruce contable</th><th scope="col">Cobrado</th></tr></thead>
              <tbody>{listasVisibles.slice((paginaListas - 1) * POR_PAGINA, paginaListas * POR_PAGINA).map(f =>
                <tr key={f.lista}>
                  <td className="whitespace-normal min-w-40">
                    <button type="button" className="cursor-pointer border-0 bg-transparent p-0 text-left font-semibold text-blue-700 underline" disabled={ocupado} onClick={() => void cargarPagina(1, f.lista)}>{f.lista}</button>
                    <p>{f.estado_imputacion}</p>
                    <p>{f.registros_aplicados}/{f.registros} registros con asiento vinculado</p>
                    {!!f.registros_procesados_sin_asiento && <p>
                      Procesados sin asiento vinculado · {f.registros_procesados_sin_asiento.toLocaleString('es-AR')}
                    </p>}
                    {f.cuotas_revertidas != null && <p className={f.cuotas_revertidas > 0 ? 'font-semibold text-red-800' : undefined}>
                      Cuotas con reversión · {f.cuotas_revertidas.toLocaleString('es-AR')}
                    </p>}
                  </td>
                  <td className="reportes-numerico">
                    {formatMoney(f.cobrado)}
                    {f.movimientos_reversion_sin_atribuir > 0 && <p>Impagos por revisar</p>}
                  </td>
                </tr>
              )}</tbody>
            </table>
          </div>
          {paginasListas > 1 && <Paginacion pagina={paginaListas} paginas={paginasListas} cambiar={setPaginaListas} />}
        </aside>}
      </div>
      {!porMovimiento && resultado.facturacion && <ResumenFacturacion
        grupos={resultado.facturacion} exportar={exportar} ocupado={ocupado} exportando={exportando}
      />}
      {!porMovimiento && <aside className="reportes-notas"><h4>Criterios de la consulta</h4><ul>{notas.map(n => <li key={n}>{n}</li>)}</ul></aside>}
    </>}
  </>;
}
