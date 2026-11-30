import { useEffect, useRef, useState } from 'react';
import { ApiError, apiClient } from '../../services/api/client';
import { formatMoney } from '../../utils/formatters';
import { descargarReporte } from './exportarReporte';
import type { Columna, Reporte } from './reportes';

const URL = '/api/v1/reportes/proyeccion-cuota-social';
const numero = (valor: number) => valor.toLocaleString('es-AR');
const normalizar = (valor: string) => valor.toLocaleLowerCase('es-AR').normalize('NFD').replace(/\p{Diacritic}/gu, '');
const coincide = (valor: string, filtro: string) => normalizar(valor).includes(normalizar(filtro.trim()));
const mensaje = (error: unknown, fallback: string) => error instanceof ApiError && !error.message.startsWith('[object Object]')
  ? error.message : fallback;
const accionSecundaria = 'cursor-pointer border-0 bg-transparent px-2 py-2 text-sm font-semibold text-blue-800 underline-offset-4 hover:underline';
const fechaLocal = (iso: string) => iso.split('-').reverse().join('/');

interface Tipo { id: number; nombre: string; activo: boolean }
interface Paquete {
  id: string;
  nombre: string;
  tipo_ids: number[];
  paquete_ids: string[];
  fecha_alta_desde?: string | null;
  fecha_alta_hasta?: string | null;
}
interface Configuracion {
  version: number;
  paquetes: Paquete[];
  paquetes_con_fecha_alta?: string[];
  admite_fecha_alta_hasta?: boolean;
}
interface MotivoRespuesta { id: string; nombre: string; excluir_por_defecto: boolean }
interface RangoAlta { desde?: string | null; hasta?: string | null }
interface Resumen { personas: number; tipos: number; esperado_centavos: number; no_activos?: number; descartados_ultima_respuesta?: number }
interface ResumenPaquete extends Resumen {
  nombre: string;
  rangos_alta?: RangoAlta[];
  tipos_sin_rango_alta?: number;
  omite_fecha_alta?: boolean;
}
interface Proyeccion extends Resumen {
  valor_centavos: number;
  filtra_ultima_respuesta?: boolean;
  motivos_aplicados?: string[];
  paquetes: ResumenPaquete[];
  detalle: (Tipo & Omit<Resumen, 'tipos'> & { rangos_alta?: RangoAlta[] })[];
}

function alternar<T>(elementos: T[], valor: T): T[] {
  return elementos.includes(valor) ? elementos.filter(item => item !== valor) : [...elementos, valor];
}

const columnas: Columna[] = [
  { key: 'nombre', titulo: 'Tipo de préstamo' },
  { key: 'personas', titulo: 'Personas', tipo: 'numero' },
  { key: 'no_activos', titulo: 'No activos descartados', tipo: 'numero' },
  { key: 'esperado_centavos', titulo: 'Cobranza esperada', tipo: 'dinero' },
];
const columnaAlta = { key: 'filtro_alta', titulo: 'Rango de alta' };
const columnaRespuesta: Columna = { key: 'descartados_ultima_respuesta', titulo: 'Descartados por respuesta bancaria', tipo: 'numero' };

function formatearRangoAlta({ desde, hasta }: RangoAlta): string {
  if (desde && hasta) return `desde ${fechaLocal(desde)} hasta ${fechaLocal(hasta)}`;
  if (desde) return `desde ${fechaLocal(desde)}`;
  if (hasta) return `hasta ${fechaLocal(hasta)}`;
  return 'sin filtro de alta';
}

function describirRangosAlta(rangos?: RangoAlta[]): string {
  if (rangos === undefined) return 'Sin filtro de alta';
  if (!rangos.length) return 'Sin fechas compatibles';
  return rangos.map(formatearRangoAlta).join(' · ');
}

function describirFiltroAlta(paquete: ResumenPaquete): string {
  if (paquete.omite_fecha_alta) return 'Filtro desactivado';
  const descripcion = describirRangosAlta(paquete.rangos_alta);
  return paquete.tipos_sin_rango_alta && paquete.rangos_alta?.length
    ? `${descripcion} · ${numero(paquete.tipos_sin_rango_alta)} sin fechas compatibles` : descripcion;
}

function EtiquetaDescarte({ cantidad, singular, plural }: { cantidad?: number; singular: string; plural: string }) {
  if (cantidad === undefined) return null;
  return <span className="inline-flex rounded-md bg-red-50 px-2 py-1 text-sm font-semibold text-red-800 tabular-nums">
    {numero(cantidad)} {cantidad === 1 ? singular : plural}
  </span>;
}

function NoActivos({ cantidad }: { cantidad?: number }) {
  return <EtiquetaDescarte cantidad={cantidad} singular="no activo descartado" plural="no activos descartados" />;
}

export function ProyeccionCuotaSocialPanel() {
  const [config, setConfig] = useState<Configuracion | null>(null);
  const [tipos, setTipos] = useState<Tipo[]>([]);
  const [seleccion, setSeleccion] = useState<string[]>([]);
  const [fechasOmitidas, setFechasOmitidas] = useState<string[]>([]);
  const [excluirUltimaRespuesta, setExcluirUltimaRespuesta] = useState(false);
  const [catalogoMotivos, setCatalogoMotivos] = useState<MotivoRespuesta[]>([]);
  const [motivosExclusion, setMotivosExclusion] = useState<string[] | null>(null);
  const [filtroPaquetes, setFiltroPaquetes] = useState('');
  const [borrador, setBorrador] = useState<Paquete | null>(null);
  const [filtroTipos, setFiltroTipos] = useState('');
  const [soloElegidos, setSoloElegidos] = useState(false);
  const [resultado, setResultado] = useState<{ datos: Proyeccion; fecha: string } | null>(null);
  const [intento, setIntento] = useState(0);
  const [ocupado, setOcupado] = useState('');
  const [error, setError] = useState('');
  const [errorEdicion, setErrorEdicion] = useState('');
  const [configDesactualizada, setConfigDesactualizada] = useState(false);
  const nombrePaquete = useRef<HTMLInputElement>(null);
  const borradorId = borrador?.id;

  useEffect(() => {
    if (borradorId) nombrePaquete.current?.focus();
  }, [borradorId]);

  useEffect(() => {
    const control = new AbortController();
    Promise.all([
      apiClient<Configuracion>(`${URL}/paquetes`, { signal: control.signal, cache: 'no-store' }),
      apiClient<Tipo[]>(`${URL}/tipos`, { signal: control.signal, cache: 'no-store' }),
      apiClient<MotivoRespuesta[]>(`${URL}/motivos-respuesta`, { signal: control.signal, cache: 'no-store' }).catch(err => {
        if (err instanceof ApiError && err.status === 404) return [];
        throw err;
      }),
    ]).then(([guardados, catalogo, motivos]) => {
      if (control.signal.aborted) return;
      setConfig(guardados);
      setTipos(catalogo);
      setCatalogoMotivos(motivos);
      if (motivos.length) {
        setMotivosExclusion(previos => previos === null
          ? motivos.filter(m => m.excluir_por_defecto).map(m => m.id)
          : previos.filter(id => motivos.some(m => m.id === id)));
      }
      setSeleccion(previa => previa.filter(id => guardados.paquetes.some(p => p.id === id)));
    }).catch(err => {
      if (!control.signal.aborted) setError(mensaje(err, 'No se pudo cargar el reporte.'));
    });
    return () => control.abort();
  }, [intento]);

  const paquetes = config?.paquetes ?? [];
  const motivosElegidos = motivosExclusion ?? [];
  const paquetesVisibles = paquetes.filter(p => coincide(p.nombre, filtroPaquetes));
  const tiposConGuardados = [...tipos, ...(borrador?.tipo_ids ?? [])
    .filter(id => !tipos.some(t => t.id === id))
    .map(id => ({ id, nombre: `Tipo #${id} sin catálogo`, activo: false }))];
  const tiposVisibles = tiposConGuardados.filter(t => coincide(`${t.id} ${t.nombre}`, filtroTipos) &&
    (!soloElegidos || borrador?.tipo_ids.includes(t.id)));
  const muestraFechaAlta = resultado?.datos.paquetes.some(p => p.omite_fecha_alta || p.tipos_sin_rango_alta ||
    p.rangos_alta?.some(r => r.desde || r.hasta));

  function recargar() {
    setConfig(null);
    setError('');
    setResultado(null);
    setBorrador(null);
    setFechasOmitidas([]);
    setConfigDesactualizada(false);
    setIntento(n => n + 1);
  }

  function editar(paquete: Paquete) {
    setFiltroTipos('');
    setSoloElegidos(false);
    setErrorEdicion('');
    setBorrador(paquete);
  }

  function cambiarSeleccion(ids: string[]) {
    setSeleccion(ids);
    setResultado(null);
    setError('');
  }

  async function guardar(paquete: Paquete) {
    if (!config || ocupado) return;
    const existe = paquetes.some(p => p.id === paquete.id);
    const actualizados = existe ? paquetes.map(p => p.id === paquete.id ? paquete : p) : [...paquetes, paquete];
    setOcupado('guardando');
    setErrorEdicion('');
    try {
      const guardados = await apiClient<Configuracion>(`${URL}/paquetes`, {
        method: 'PUT', body: JSON.stringify({ version: config.version, paquetes: actualizados }),
      });
      setConfig(guardados);
      cambiarSeleccion(existe ? seleccion : [paquete.id]);
      setFechasOmitidas(ids => ids.filter(id => id !== paquete.id));
      setBorrador(null);
      setFiltroPaquetes('');
    } catch (err) {
      setErrorEdicion(mensaje(err, 'No se pudo guardar el paquete. Revisá el nombre y los tipos seleccionados.'));
      setConfigDesactualizada(err instanceof ApiError && err.status === 409);
    } finally {
      setOcupado('');
    }
  }

  async function calcular() {
    if (!config || !seleccion.length || ocupado) return;
    setOcupado('calculando');
    setError('');
    setResultado(null);
    try {
      const datos = await apiClient<Proyeccion>(`${URL}/calcular`, {
        method: 'POST', body: JSON.stringify({
          version: config.version,
          paquete_ids: seleccion,
          omitir_fecha_alta_paquete_ids: fechasOmitidas.filter(id => seleccion.includes(id) && config.paquetes_con_fecha_alta?.includes(id)),
          excluir_por_ultima_respuesta: excluirUltimaRespuesta,
          motivos_exclusion: motivosElegidos,
        }),
      });
      setResultado({ datos, fecha: new Date().toISOString() });
    } catch (err) {
      setError(mensaje(err, 'No se pudo calcular la proyección.'));
      setConfigDesactualizada(err instanceof ApiError && err.status === 409);
    } finally {
      setOcupado('');
    }
  }

  async function exportar() {
    if (!resultado || ocupado) return;
    setOcupado('exportando');
    setError('');
    const { datos, fecha } = resultado;
    const columnasExcel = [...columnas, columnaAlta, ...(datos.filtra_ultima_respuesta ? [columnaRespuesta] : [])];
    const reporte: Reporte = {
      titulo: 'Proyección de cuotas sociales', columnas: columnasExcel,
      filas: datos.detalle.map(({ nombre, personas, esperado_centavos, no_activos, rangos_alta, descartados_ultima_respuesta }) => ({
        nombre, personas, esperado_centavos, no_activos: no_activos ?? null,
        filtro_alta: describirRangosAlta(rangos_alta),
        descartados_ultima_respuesta: descartados_ultima_respuesta ?? null,
      })),
      resumen: [
        { titulo: 'Personas únicas', valor: datos.personas },
        ...(datos.no_activos === undefined ? [] : [{ titulo: 'No activos descartados', valor: datos.no_activos }]),
        ...(datos.filtra_ultima_respuesta ? [{ titulo: columnaRespuesta.titulo, valor: datos.descartados_ultima_respuesta ?? 0 }] : []),
        { titulo: 'Cuota por persona', valor: datos.valor_centavos, dinero: true },
        { titulo: 'Cobranza esperada', valor: datos.esperado_centavos, dinero: true },
      ],
      notas: [
        'Personas activas de los tipos seleccionados con plan vigente de cuota social en CoopYa SQL.',
        'No activos descartados son las personas con plan vigente excluidas por su estado en CoopYa.',
        'Los subtotales de paquetes se pueden superponer. El total general cuenta a cada persona una vez.',
        ...(datos.filtra_ultima_respuesta ? [
          'Se consultan los resultados de cuota social de CoopYa y la MV de Oracle con identidad verificada.',
          `Motivos de exclusión aplicados · ${datos.motivos_aplicados?.join(', ') ?? 'predeterminados'}.`,
        ] : []),
      ],
      advertencias: [],
      anexos: [{
        titulo: 'Por paquete',
        columnas: [{ key: 'nombre', titulo: 'Paquete' }, { key: 'tipos', titulo: 'Tipos', tipo: 'numero' }, ...columnasExcel.slice(1)],
        filas: datos.paquetes.map(p => ({
          nombre: p.nombre, tipos: p.tipos, personas: p.personas, esperado_centavos: p.esperado_centavos,
          no_activos: p.no_activos ?? null, filtro_alta: describirFiltroAlta(p),
          descartados_ultima_respuesta: p.descartados_ultima_respuesta ?? null,
        })),
      }],
    };
    try {
      await descargarReporte(reporte, {
        tipo: 'proyeccion-cuota-social', desde: '', hasta: '', buscar: datos.paquetes.map(p => p.nombre).join(', '),
        numeroPrestamo: '', estadoPrestamo: '', estadoCuota: '',
      }, fecha);
    } catch {
      setError('No se pudo descargar el Excel. Volvé a intentar.');
    } finally {
      setOcupado('');
    }
  }

  return <div className="mt-5 space-y-5">
    <div>
      <h3 className="font-semibold">Proyección de cuotas sociales</h3>
      <p>Multiplica $5.500 por cada persona activa con plan de cuota social vigente en los paquetes elegidos.</p>
    </div>
    {error && <div className="reportes-error" role="alert">{error}{(!config || configDesactualizada) && <button type="button" className={accionSecundaria} onClick={recargar}>{config ? 'Recargar paquetes' : 'Reintentar'}</button>}</div>}
    {!config && !error && <p role="status">Cargando tus paquetes y los tipos de CoopYa…</p>}
    {config && <section className="reportes-resultado" aria-labelledby="paquetes-cobranza">
      <div className="reportes-barra">
        <div><h3 id="paquetes-cobranza">Mis paquetes</h3><p>Los paquetes se guardan en tu cuenta.</p></div>
        <button type="button" className="reportes-primario" disabled={!!ocupado || !!borrador} onClick={() => editar({ id: crypto.randomUUID(), nombre: '', tipo_ids: [], paquete_ids: [] })}>Nuevo paquete</button>
      </div>
      {paquetes.length > 0 && <div className="px-5 pb-5 space-y-3">
        <label className="flex flex-col gap-1 text-sm font-semibold">Buscar paquetes
          <input className="w-full sm:max-w-xs" type="search" value={filtroPaquetes} onChange={e => setFiltroPaquetes(e.target.value)} />
        </label>
        <ul className="m-0 max-h-60 list-none overflow-auto divide-y divide-slate-200 rounded-lg border border-slate-200 p-0">
          {paquetesVisibles.map(p => <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
            <label className="flex min-w-0 flex-1 items-center gap-3 cursor-pointer">
              <input className="shrink-0 accent-blue-600" type="checkbox" checked={seleccion.includes(p.id)} disabled={!!ocupado} onChange={() => cambiarSeleccion(alternar(seleccion, p.id))} />
              <span className="min-w-0 wrap-break-word text-sm">{p.nombre}</span>
            </label>
            {config.paquetes_con_fecha_alta?.includes(p.id) && <label className="order-last flex w-full cursor-pointer items-center gap-2 pl-6 text-sm text-slate-700 sm:order-none sm:w-auto sm:pl-0">
              <input className="shrink-0 accent-blue-600" type="checkbox" aria-label={`Aplicar filtro de alta de ${p.nombre}`}
                checked={!fechasOmitidas.includes(p.id)} disabled={!!ocupado} onChange={() => {
                  setFechasOmitidas(ids => alternar(ids, p.id));
                  setResultado(null);
                }} />
              {p.fecha_alta_desde || p.fecha_alta_hasta
                ? `Aplicar alta ${formatearRangoAlta({ desde: p.fecha_alta_desde, hasta: p.fecha_alta_hasta })}`
                : 'Aplicar fechas de alta guardadas'}
            </label>}
            <button type="button" className={accionSecundaria} aria-label={`Editar ${p.nombre}`} disabled={!!ocupado} onClick={() => editar(p)}>Editar</button>
          </li>)}
          {!paquetesVisibles.length && <li className="px-3 py-2 text-sm">No hay paquetes para esa búsqueda.</li>}
        </ul>
        {catalogoMotivos.length > 0 && <label className="flex cursor-pointer items-start gap-2 text-sm font-semibold">
          <input className="mt-0.5 shrink-0 accent-blue-600" type="checkbox" checked={excluirUltimaRespuesta} disabled={!!ocupado}
            aria-describedby="proyeccion-ayuda-respuesta" onChange={e => {
              setExcluirUltimaRespuesta(e.target.checked);
              setResultado(null);
              setError('');
            }} />
          Excluir por última respuesta bancaria
        </label>}
        {catalogoMotivos.length > 0 && <p id="proyeccion-ayuda-respuesta">Cruza la última respuesta disponible de CoopYa y Oracle según los motivos que marques.</p>}
        {catalogoMotivos.length > 0 && excluirUltimaRespuesta && <details className="max-w-lg rounded-lg border border-slate-200">
          <summary className="cursor-pointer px-3 py-2 text-sm font-semibold">Motivos de exclusión · {numero(motivosElegidos.length)} seleccionados</summary>
          <div className="max-h-64 overflow-auto border-t border-slate-200 px-3 py-1">
            {catalogoMotivos.map(m => <label key={m.id} className="flex cursor-pointer items-center gap-2 py-2 text-sm">
              <input type="checkbox" className="shrink-0 accent-blue-600" checked={motivosElegidos.includes(m.id)} disabled={!!ocupado}
                onChange={() => {
                  setMotivosExclusion(previos => alternar(previos ?? [], m.id));
                  setResultado(null);
                  setError('');
                }} />
              {m.nombre}
            </label>)}
          </div>
        </details>}
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" className="reportes-primario" disabled={!seleccion.length || !!ocupado} onClick={() => void calcular()}>{ocupado === 'calculando' ? 'Calculando…' : 'Calcular proyección'}</button>
          {ocupado === 'calculando' && excluirUltimaRespuesta && motivosElegidos.length > 0 && <span className="text-sm text-slate-600" role="status">Consultando CoopYa y Oracle…</span>}
          <span className="text-sm text-slate-600" role="status">{numero(seleccion.length)} seleccionados</span>
          {!!seleccion.length && <button type="button" className={accionSecundaria} disabled={!!ocupado} onClick={() => cambiarSeleccion([])}>Limpiar selección</button>}
        </div>
      </div>}
      {!paquetes.length && !borrador && <p className="px-5 pb-5">Creá un paquete para empezar a calcular la cobranza.</p>}
    </section>}
    {borrador && <form className="reportes-resultado p-5 space-y-4" onSubmit={e => { e.preventDefault(); void guardar(borrador); }}>
      <h3 className="font-semibold">{paquetes.some(p => p.id === borrador.id) ? 'Editar paquete' : 'Nuevo paquete'}</h3>
      {errorEdicion && <div className="reportes-error" role="alert">{errorEdicion}{configDesactualizada && <button type="button" className={accionSecundaria} onClick={recargar}>Recargar paquetes</button>}</div>}
      <div className="grid max-w-4xl gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <label className="flex flex-col gap-1 text-sm font-semibold">Nombre del paquete
          <input ref={nombrePaquete} required maxLength={100} value={borrador.nombre} disabled={!!ocupado} onChange={e => setBorrador({ ...borrador, nombre: e.target.value })} />
        </label>
        <label className="flex flex-col gap-1 text-sm font-semibold">Fecha de alta desde (opcional)
          <input type="date" value={borrador.fecha_alta_desde ?? ''} max={borrador.fecha_alta_hasta ?? undefined}
            disabled={!!ocupado} aria-describedby="proyeccion-ayuda-alta"
            onChange={e => setBorrador({ ...borrador, fecha_alta_desde: e.target.value || null })} />
        </label>
        {config?.admite_fecha_alta_hasta && <label className="flex flex-col gap-1 text-sm font-semibold">Fecha de alta hasta (opcional)
          <input type="date" value={borrador.fecha_alta_hasta ?? ''} min={borrador.fecha_alta_desde ?? undefined}
            disabled={!!ocupado} aria-describedby="proyeccion-ayuda-alta"
            onChange={e => setBorrador({ ...borrador, fecha_alta_hasta: e.target.value || null })} />
        </label>}
      </div>
      <p id="proyeccion-ayuda-alta">Se incluyen los días de inicio y de tope. Podés desactivar el filtro al consultar.</p>
      <div className="grid items-start gap-5 lg:grid-cols-2">
        <fieldset className="m-0 min-w-0 space-y-2 border-0 p-0" disabled={!!ocupado}>
          <legend className="mb-2 p-0 font-semibold">Tipos de préstamo ({borrador.tipo_ids.length})</legend>
          <label className="flex flex-col gap-1 text-sm">Buscar por nombre o código
            <input type="search" value={filtroTipos} onChange={e => setFiltroTipos(e.target.value)} />
          </label>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={soloElegidos} onChange={e => setSoloElegidos(e.target.checked)} />Ver solo elegidos</label>
          <div className="max-h-64 overflow-auto rounded-lg border border-slate-200 divide-y divide-slate-200">
            {tiposVisibles.map(t => <label className="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer" key={t.id}>
              <input className="shrink-0 accent-blue-600" type="checkbox" checked={borrador.tipo_ids.includes(t.id)} onChange={() => setBorrador({ ...borrador, tipo_ids: alternar(borrador.tipo_ids, t.id) })} />
              <span><span className="tabular-nums text-slate-600">{t.id}</span> · {t.nombre}{!t.activo && ' (inactivo)'}</span>
            </label>)}
            {!tiposVisibles.length && <p className="px-3 pb-2">No hay tipos para esa búsqueda.</p>}
          </div>
        </fieldset>
        <fieldset className="m-0 min-w-0 space-y-2 border-0 p-0" disabled={!!ocupado}>
          <legend className="mb-2 p-0 font-semibold">Incluir otros paquetes ({borrador.paquete_ids.length})</legend>
          <div className="max-h-64 overflow-auto rounded-lg border border-slate-200 divide-y divide-slate-200">
            {paquetes.filter(p => p.id !== borrador.id).map(p => <label className="flex items-center gap-3 px-3 py-2 text-sm cursor-pointer" key={p.id}>
              <input type="checkbox" checked={borrador.paquete_ids.includes(p.id)} onChange={() => setBorrador({ ...borrador, paquete_ids: alternar(borrador.paquete_ids, p.id) })} />
              <span className="min-w-0 wrap-break-word">{p.nombre}</span>
            </label>)}
            {!paquetes.some(p => p.id !== borrador.id) && <p className="px-3 pb-2">Todavía no tenés otros paquetes guardados.</p>}
          </div>
        </fieldset>
      </div>
      <div className="flex flex-wrap gap-3 items-center">
        <button type="submit" className="reportes-primario" disabled={!!ocupado || (!borrador.tipo_ids.length && !borrador.paquete_ids.length)}>{ocupado === 'guardando' ? 'Guardando…' : 'Guardar paquete'}</button>
        <button type="button" className={accionSecundaria} disabled={!!ocupado} onClick={() => setBorrador(null)}>Cancelar</button>
      </div>
    </form>}
    {resultado && <section className="reportes-resultado" aria-labelledby="resultado-proyeccion">
      <div className="reportes-barra">
        <div>
          <h3 id="resultado-proyeccion">Cobranza esperada</h3>
          <strong className="text-2xl tabular-nums">{formatMoney(resultado.datos.esperado_centavos)}</strong>
          <p>{numero(resultado.datos.personas)} personas únicas × {formatMoney(resultado.datos.valor_centavos)} · {numero(resultado.datos.tipos)} tipos</p>
          {muestraFechaAlta && resultado.datos.paquetes.length === 1 && <p>Rango de alta · {describirFiltroAlta(resultado.datos.paquetes[0])}</p>}
          <div className="mt-2 flex flex-wrap gap-2">
            <NoActivos cantidad={resultado.datos.no_activos} />
            {resultado.datos.filtra_ultima_respuesta && <EtiquetaDescarte cantidad={resultado.datos.descartados_ultima_respuesta ?? 0}
              singular="descartado por respuesta bancaria" plural="descartados por respuesta bancaria" />}
          </div>
          {!!resultado.datos.motivos_aplicados?.length && <p>Motivos aplicados · {resultado.datos.motivos_aplicados.join(', ')}</p>}
        </div>
        <button type="button" className="reportes-excel" disabled={!!ocupado} onClick={() => void exportar()}>{ocupado === 'exportando' ? 'Preparando Excel…' : 'Descargar Excel (.xlsx)'}</button>
      </div>
      {resultado.datos.paquetes.length > 1 && <>
        <p className="px-5 pb-3">Los paquetes pueden compartir tipos. Cada persona se cuenta una vez en el total general.</p>
        <div className="reportes-tabla" tabIndex={0} aria-label="Subtotales por paquete">
          <table>
            <thead><tr><th scope="col">Paquete</th><th scope="col">Tipos</th><th scope="col">Personas</th><th scope="col">No activos</th><th scope="col">Cobranza esperada</th>{muestraFechaAlta && <th scope="col">{columnaAlta.titulo}</th>}{resultado.datos.filtra_ultima_respuesta && <th scope="col">{columnaRespuesta.titulo}</th>}</tr></thead>
            <tbody>{resultado.datos.paquetes.map(p => <tr key={p.nombre}>
              <td>{p.nombre}</td><td>{numero(p.tipos)}</td><td>{numero(p.personas)}</td>
              <td><NoActivos cantidad={p.no_activos} /></td><td>{formatMoney(p.esperado_centavos)}</td>
              {muestraFechaAlta && <td>{describirFiltroAlta(p)}</td>}
              {resultado.datos.filtra_ultima_respuesta && <td>{numero(p.descartados_ultima_respuesta ?? 0)}</td>}
            </tr>)}</tbody>
          </table>
        </div>
      </>}
      <details className="border-t border-slate-200">
        <summary className="cursor-pointer px-5 py-3 font-semibold">Ver desglose por tipo de préstamo</summary>
        <div className="reportes-tabla" tabIndex={0} aria-label="Desglose por tipo de préstamo">
          <table>
            <thead><tr>{columnas.map(c => <th key={c.key} scope="col">{c.titulo}</th>)}{muestraFechaAlta && <th scope="col">{columnaAlta.titulo}</th>}{resultado.datos.filtra_ultima_respuesta && <th scope="col">{columnaRespuesta.titulo}</th>}</tr></thead>
            <tbody>{resultado.datos.detalle.map(t => <tr key={t.id}>
              <td>{t.nombre}</td><td>{numero(t.personas)}</td><td>{t.no_activos === undefined ? '—' : numero(t.no_activos)}</td>
              <td>{formatMoney(t.esperado_centavos)}</td>
              {muestraFechaAlta && <td>{describirRangosAlta(t.rangos_alta)}</td>}
              {resultado.datos.filtra_ultima_respuesta && <td>{numero(t.descartados_ultima_respuesta ?? 0)}</td>}
            </tr>)}</tbody>
          </table>
        </div>
      </details>
    </section>}
  </div>;
}
