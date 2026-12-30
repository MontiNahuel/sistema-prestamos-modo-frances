import { useEffect, useRef, useState } from 'react';
import { apiClient } from '../../services/api/client';
import { formatMoney } from '../../utils/formatters';
import { listarTiposOrganismo } from '../reportes_monolito/filtrosMasivosApi';
import type { TipoOrganismoItem } from '../reportes_monolito/filtrosMasivosApi';

const BASE = '/api/v1/reportes/presentaciones';
const POR_PAGINA = 50;
const CANALES = {
  BAPRO: 'Banco Provincia',
  NACION: 'Banco Nación',
  ICBC: 'ICBC',
  COMERCIO: 'Comercio',
};
const SIN_FILTROS = { canal: '', empresa_cuit: '', prestador_id: '', nro_archivo: '', archivo: '', desde: '', hasta: '', tipo_organismo_id: '' };
const numero = new Intl.NumberFormat('es-AR');
const tiposImporte: Record<string, string> = {
  CuotaSocial: 'Cuota social',
  Servicio: 'Servicio',
  Asistodo: 'Asistodo',
};

interface Prestador {
  id: number;
  nombre: string;
}

interface Presentacion {
  canal: keyof typeof CANALES;
  nro_archivo: number;
  nombre_archivo: string | null;
  fecha_generacion: string | null;
  fecha_impacto?: string | null;
  fecha_impacto_hasta?: string | null;
  empresa_cuit?: string | null;
  empresa_nombre?: string | null;
  prestadores?: Prestador[];
  prestadores_origen?: 'cuotas' | 'personas' | 'solo_cuota_social' | null;
  tipo_exportacion: string | null;
  tipo_importe: string | null;
  registros: number | null;
  importe_centavos: number | null;
}

interface EmpresaPresentada {
  cuit: string;
  nombre: string | null;
}

interface Pagina {
  filas: Presentacion[];
  hay_siguiente: boolean;
  prestadores_disponibles?: Prestador[];
  prestadores_disponibles_error?: boolean;
}

interface GrupoOrganismo {
  nombre: string | null;
  registros: number;
  personas: number;
  importe_centavos: number | null;
}

interface Detalle {
  operador: string | null;
  personas: number;
  tipos_organismo: (GrupoOrganismo & { tipo_id: number | null })[];
  organismos?: (GrupoOrganismo & { organismo_id: number | null })[];
}

/** Muestra la fecha de generación tal como quedó registrada en SQL. */
function fechaGeneracion(valor: string | null): string {
  if (!valor) return '—';
  const [fecha, hora] = valor.split('T');
  return `${fecha.split('-').reverse().join('/')} ${hora?.slice(0, 5) ?? ''}`.trim();
}

/** Muestra la fecha de barrido o el rango cuando un archivo incluye varias fechas. */
function fechaImpacto(fila: Presentacion): string {
  const fecha = fechaGeneracion(fila.fecha_impacto ?? null);
  return fila.fecha_impacto_hasta ? `${fecha} al ${fechaGeneracion(fila.fecha_impacto_hasta)}` : fecha;
}

/** Presenta los conceptos del archivo con los nombres que usa el sistema. */
function tipoImporte(valor: string | null): string {
  return valor?.split('+').map(tipo => tiposImporte[tipo.trim()] ?? tipo.trim()).join(' + ') || '—';
}

/** Conserva la diferencia entre un importe de cero y un importe sin informar. */
function importe(valor: number | null): string {
  return valor == null ? '—' : formatMoney(valor);
}

/** Muestra los prestadores de la lista y aclara cuando se dedujeron o no corresponden. */
function PrestadoresLista({ fila }: { fila: Presentacion }) {
  const nombres = fila.prestadores?.map(prestador => prestador.nombre).join(', ');
  if (nombres) return <>
    {nombres}
    {fila.prestadores_origen === 'personas' && <small className="block font-normal text-slate-600">Según los préstamos de las personas</small>}
  </>;
  return <>{fila.prestadores_origen === 'solo_cuota_social' ? 'No lleva servicios' : 'Sin identificar'}</>;
}

/** Muestra las personas, registros e importes agrupados en el detalle. */
function TablaOrganismos({ grupos, columna, tituloId }: {
  grupos: (GrupoOrganismo & { id: number | null })[];
  columna: 'Tipo' | 'Organismo';
  tituloId: string;
}) {
  return (
    <div className="reportes-tabla" tabIndex={0} aria-labelledby={tituloId}>
      <table>
        <thead><tr>
          <th scope="col">{columna}</th>
          <th scope="col" className="reportes-numerico">Personas</th>
          <th scope="col" className="reportes-numerico">Registros</th>
          <th scope="col" className="reportes-numerico">Importe</th>
        </tr></thead>
        <tbody>
          {grupos.map(grupo => (
            <tr key={grupo.id ?? 'sin-identificar'}>
              <td className="min-w-28 whitespace-normal">
                {grupo.nombre?.trim() || (grupo.id == null ? `Sin ${columna.toLowerCase()} identificado` : `${columna} #${grupo.id}`)}
                {columna === 'Organismo' && grupo.id != null && grupo.nombre?.trim() && (
                  <span className="ml-1 whitespace-nowrap text-xs text-slate-600">#{grupo.id}</span>
                )}
              </td>
              <td className="reportes-numerico">{numero.format(grupo.personas)}</td>
              <td className="reportes-numerico">{numero.format(grupo.registros)}</td>
              <td className="reportes-numerico">{importe(grupo.importe_centavos)}</td>
            </tr>
          ))}
          {!grupos.length && <tr><td colSpan={4} className="reportes-sin-datos">Sin registros detallados.</td></tr>}
        </tbody>
      </table>
    </div>
  );
}

/** Carga el desglose al seleccionar una presentación. */
function DetalleLateral({ fila, cerrar }: { fila: Presentacion; cerrar: () => void }) {
  const [detalle, setDetalle] = useState<Detalle | null>(null);
  const [error, setError] = useState('');
  const [intento, setIntento] = useState(0);
  const panel = useRef<HTMLElement>(null);
  const { canal, nro_archivo } = fila;

  useEffect(() => {
    if (window.matchMedia('(max-width: 1023px)').matches) {
      panel.current?.scrollIntoView({ block: 'nearest' });
    }
  }, []);

  useEffect(() => {
    const control = new AbortController();
    apiClient<Detalle>(`${BASE}/${canal}/${nro_archivo}`, { signal: control.signal })
      .then(datos => { if (!control.signal.aborted) setDetalle(datos); })
      .catch(err => { if (!control.signal.aborted) setError(err.message); });
    return () => control.abort();
  }, [canal, nro_archivo, intento]);

  return (
    <aside ref={panel} id="detalle-presentacion" className="reportes-resultado min-w-0 lg:sticky lg:top-4" aria-labelledby="presentacion-detalle-titulo">
      <div className="reportes-barra">
        <div className="min-w-0">
          <h3 id="presentacion-detalle-titulo">{CANALES[canal]} · Lista {nro_archivo}</h3>
          <p className="break-all">{fila.nombre_archivo || 'Sin nombre de archivo'}</p>
        </div>
        <button type="button" className="cursor-pointer rounded-md border border-slate-300 px-2 py-1 text-sm" onClick={cerrar}>
          Cerrar detalle
        </button>
      </div>
      <dl className="m-0 grid grid-cols-2 gap-3 border-y border-slate-200 bg-slate-50 p-4 text-sm">
        <div><dt className="text-slate-600">Generada el</dt><dd className="m-0 font-semibold">{fechaGeneracion(fila.fecha_generacion)}</dd></div>
        <div><dt className="text-slate-600">Impacto / barrido</dt><dd className="m-0 font-semibold">{fechaImpacto(fila)}</dd></div>
        <div><dt className="text-slate-600">Empresa</dt><dd className="m-0 font-semibold">{fila.empresa_nombre || fila.empresa_cuit || 'Sin identificar'}</dd></div>
        <div><dt className="text-slate-600">Prestador</dt><dd className="m-0 font-semibold"><PrestadoresLista fila={fila} /></dd></div>
        <div><dt className="text-slate-600">Modalidad</dt><dd className="m-0 font-semibold">{fila.tipo_exportacion || '—'}</dd></div>
        <div><dt className="text-slate-600">Tipo de lista</dt><dd className="m-0 font-semibold">{tipoImporte(fila.tipo_importe)}</dd></div>
        <div><dt className="text-slate-600">Importe presentado</dt><dd className="m-0 font-semibold">{importe(fila.importe_centavos)}</dd></div>
        <div><dt className="text-slate-600">Registros</dt><dd className="m-0 font-semibold">{fila.registros == null ? '—' : numero.format(fila.registros)}</dd></div>
        {detalle && <>
          <div><dt className="text-slate-600">Personas identificadas</dt><dd className="m-0 font-semibold">{numero.format(detalle.personas)}</dd></div>
          <div className="col-span-2"><dt className="text-slate-600">Operador</dt><dd className="m-0 font-semibold">{detalle.operador || '—'}</dd></div>
        </>}
      </dl>
      {error ? (
        <div className="m-4 rounded-lg bg-red-50 p-3 text-sm text-red-800" role="alert">
          {error}
          <button type="button" className="ml-2 cursor-pointer font-semibold underline" onClick={() => { setError(''); setIntento(i => i + 1); }}>
            Reintentar
          </button>
        </div>
      ) : !detalle ? <p className="p-4" role="status">Cargando desglose por organismo…</p> : (
        <>
          <div className="reportes-barra">
            <div>
              <h3 id="presentacion-tipos-titulo">Tipos de organismo</h3>
              <p>Según el tipo registrado actualmente en el padrón.</p>
            </div>
          </div>
          <TablaOrganismos
            grupos={detalle.tipos_organismo.map(tipo => ({ ...tipo, id: tipo.tipo_id }))}
            columna="Tipo"
            tituloId="presentacion-tipos-titulo"
          />
          <section className="border-t-2 border-slate-200" aria-labelledby="presentacion-organismos-titulo">
            <div className="reportes-barra">
              <h3 id="presentacion-organismos-titulo">Organismos (TipoEnte)</h3>
            </div>
            {detalle.organismos ? (
              <TablaOrganismos
                grupos={detalle.organismos.map(organismo => ({ ...organismo, id: organismo.organismo_id }))}
                columna="Organismo"
                tituloId="presentacion-organismos-titulo"
              />
            ) : <p className="px-5 pb-4">Desglose por organismo no disponible.</p>}
          </section>
        </>
      )}
    </aside>
  );
}

/** Lista las presentaciones generadas en CoopYa SQL y permite abrir su desglose. */
export function PresentacionesReportePanel() {
  const [filtros, setFiltros] = useState(SIN_FILTROS);
  const [consulta, setConsulta] = useState({ filtros: SIN_FILTROS, pagina: 1 });
  const [resultado, setResultado] = useState<Pagina | null>(null);
  const [seleccion, setSeleccion] = useState<Presentacion | null>(null);
  const [tipos, setTipos] = useState<TipoOrganismoItem[]>([]);
  const [errorTipos, setErrorTipos] = useState(false);
  const [empresas, setEmpresas] = useState<EmpresaPresentada[]>([]);
  const [errorEmpresas, setErrorEmpresas] = useState(false);
  const [prestadores, setPrestadores] = useState<Prestador[]>([]);
  const [error, setError] = useState('');
  const [errorRango, setErrorRango] = useState('');

  useEffect(() => {
    const control = new AbortController();
    listarTiposOrganismo(control.signal)
      .then(datos => { if (!control.signal.aborted) setTipos(datos); })
      .catch(() => { if (!control.signal.aborted) setErrorTipos(true); });
    apiClient<EmpresaPresentada[]>(`${BASE}/empresas`, { signal: control.signal })
      .then(datos => { if (!control.signal.aborted) setEmpresas(datos); })
      .catch(() => { if (!control.signal.aborted) setErrorEmpresas(true); });
    return () => control.abort();
  }, []);

  useEffect(() => {
    const control = new AbortController();
    const params = new URLSearchParams({ offset: String((consulta.pagina - 1) * POR_PAGINA), limite: String(POR_PAGINA) });
    for (const [nombre, valor] of Object.entries(consulta.filtros)) {
      if (valor.trim()) params.set(nombre, valor.trim());
    }
    apiClient<Pagina>(`${BASE}?${params}`, { signal: control.signal })
      .then(datos => {
        if (control.signal.aborted) return;
        setResultado(datos);
        if (datos.prestadores_disponibles) setPrestadores(datos.prestadores_disponibles);
      })
      .catch(err => { if (!control.signal.aborted) setError(err.message); });
    return () => control.abort();
  }, [consulta]);

  /** Cambia un filtro del formulario sin alterar la consulta aplicada. */
  function cambiarFiltro(nombre: keyof typeof SIN_FILTROS, valor: string) {
    setFiltros(previos => ({ ...previos, [nombre]: valor }));
    setErrorRango('');
  }

  /** Actualiza la página o ejecuta una nueva consulta con los filtros indicados. */
  function consultar(pagina: number, aplicados = consulta.filtros) {
    setSeleccion(null);
    setResultado(null);
    setError('');
    setErrorRango('');
    setConsulta({ filtros: aplicados, pagina });
  }

  const cargando = !resultado && !error;
  return (
    <section className="mt-5" aria-labelledby="presentaciones-titulo">
      <div className="reportes-encabezado">
        <div>
          <h2 id="presentaciones-titulo">Presentaciones generadas</h2>
          <p>Consultá los archivos generados en CoopYa SQL y abrí el desglose de cada lista.</p>
        </div>
      </div>
      <form className="reportes-filtros" onSubmit={e => {
        e.preventDefault();
        if (filtros.desde && filtros.hasta && filtros.desde > filtros.hasta) {
          setErrorRango('La fecha desde debe ser anterior o igual a la fecha hasta.');
          return;
        }
        consultar(1, filtros);
      }}>
        <label>Canal
          <select value={filtros.canal} onChange={e => cambiarFiltro('canal', e.target.value)}>
            <option value="">Todos</option>
            {Object.entries(CANALES).map(([codigo, nombre]) => <option key={codigo} value={codigo}>{nombre}</option>)}
          </select>
        </label>
        <label>Empresa
          <select value={filtros.empresa_cuit} disabled={!empresas.length} onChange={e => cambiarFiltro('empresa_cuit', e.target.value)}>
            <option value="">Todas</option>
            {empresas.map(empresa => (
              <option key={empresa.cuit} value={empresa.cuit}>
                {empresa.nombre ? `${empresa.nombre} · ${empresa.cuit}` : empresa.cuit}
              </option>
            ))}
          </select>
        </label>
        <label>Prestador
          <select value={filtros.prestador_id} disabled={!prestadores.length} onChange={e => cambiarFiltro('prestador_id', e.target.value)}>
            <option value="">Todos</option>
            {prestadores.map(prestador => <option key={prestador.id} value={prestador.id}>{prestador.nombre}</option>)}
          </select>
        </label>
        <label>Desde
          <input type="date" value={filtros.desde} onChange={e => cambiarFiltro('desde', e.target.value)} />
        </label>
        <label>Hasta
          <input type="date" value={filtros.hasta} onChange={e => cambiarFiltro('hasta', e.target.value)} />
        </label>
        <label>N.º de lista
          <input type="number" min={0} max={2147483647} step={1} value={filtros.nro_archivo} onChange={e => cambiarFiltro('nro_archivo', e.target.value)} />
        </label>
        <label className="reportes-busqueda">Nombre del archivo
          <input type="search" maxLength={200} value={filtros.archivo} onChange={e => cambiarFiltro('archivo', e.target.value)} />
        </label>
        <label>Tipo de organismo
          <select value={filtros.tipo_organismo_id} disabled={!tipos.length} onChange={e => cambiarFiltro('tipo_organismo_id', e.target.value)}>
            <option value="">Todos</option>
            {tipos.map(tipo => <option key={tipo.id} value={tipo.id}>{tipo.nombre}</option>)}
          </select>
        </label>
        <button type="submit" className="reportes-primario">Consultar</button>
        <button type="button" className="cursor-pointer rounded-md border border-slate-300 px-3 py-2.5 text-sm font-semibold" onClick={() => { setFiltros(SIN_FILTROS); consultar(1, SIN_FILTROS); }}>
          Limpiar
        </button>
      </form>
      {errorEmpresas && <div className="reportes-advertencia" role="status">No se pudo cargar el filtro por empresa.</div>}
      {resultado?.prestadores_disponibles_error && <div className="reportes-advertencia" role="status">No se pudieron verificar los prestadores de las listas.</div>}
      {errorTipos && <div className="reportes-advertencia" role="status">No se pudo cargar el filtro por tipo de organismo.</div>}
      {errorRango && <div className="reportes-error" role="alert">{errorRango}</div>}
      {error && <div className="reportes-error" role="alert">
        {error}
        <button type="button" className="ml-2 cursor-pointer font-semibold underline" onClick={() => consultar(consulta.pagina)}>Reintentar</button>
      </div>}
      {cargando && <div className="reportes-vacio" role="status">Cargando presentaciones…</div>}
      {resultado && <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(360px,40%)]">
        <div className="reportes-resultado min-w-0">
          <div className="reportes-barra">
            <div>
              <h3>Presentaciones</h3>
              {consulta.filtros.prestador_id && <p>Listas con servicios de este prestador.</p>}
              {(consulta.filtros.tipo_organismo_id || consulta.filtros.prestador_id) && (
                <p>Los importes y registros corresponden a cada lista completa.</p>
              )}
            </div>
          </div>
          <div className="reportes-tabla" tabIndex={0} aria-label="Presentaciones encontradas">
            <table>
              <thead><tr>
                <th scope="col">Lista / Canal</th>
                <th scope="col">Empresa</th>
                <th scope="col">Prestador</th>
                <th scope="col">Tipo de lista</th>
                <th scope="col">Generación</th>
                <th scope="col">Impacto / barrido</th>
                <th scope="col">Registros</th>
                <th scope="col">Importe</th>
              </tr></thead>
              <tbody>
                {resultado.filas.map(fila => {
                  const activa = seleccion?.canal === fila.canal && seleccion.nro_archivo === fila.nro_archivo;
                  return (
                    <tr key={`${fila.canal}-${fila.nro_archivo}`} className={`cursor-pointer hover:[&>td]:bg-blue-50 ${activa ? '[&>td]:bg-blue-100' : ''}`} onClick={() => setSeleccion(fila)}>
                      <td className="min-w-40 whitespace-normal">
                        <button type="button" aria-pressed={activa} className="cursor-pointer text-left font-semibold text-blue-700 underline" onClick={e => { e.stopPropagation(); setSeleccion(fila); }}>
                          {fila.nro_archivo} · {CANALES[fila.canal]}
                        </button>
                        {fila.nombre_archivo && <p className="break-all">{fila.nombre_archivo}</p>}
                      </td>
                      <td>{fila.empresa_nombre || fila.empresa_cuit || 'Sin identificar'}</td>
                      <td className="whitespace-normal"><PrestadoresLista fila={fila} /></td>
                      <td className="whitespace-normal">{tipoImporte(fila.tipo_importe)}</td>
                      <td>{fechaGeneracion(fila.fecha_generacion)}</td>
                      <td>{fechaImpacto(fila)}</td>
                      <td className="reportes-numerico">{fila.registros == null ? '—' : numero.format(fila.registros)}</td>
                      <td className="reportes-numerico">{importe(fila.importe_centavos)}</td>
                    </tr>
                  );
                })}
                {!resultado.filas.length && <tr><td colSpan={8} className="reportes-sin-datos">No se encontraron presentaciones con estos filtros.</td></tr>}
              </tbody>
            </table>
          </div>
          {(consulta.pagina > 1 || resultado.hay_siguiente) && <div className="reportes-paginacion">
            <span>Página {consulta.pagina}</span>
            <div>
              <button type="button" disabled={consulta.pagina === 1} onClick={() => consultar(consulta.pagina - 1)}>Anterior</button>
              <button type="button" disabled={!resultado.hay_siguiente} onClick={() => consultar(consulta.pagina + 1)}>Siguiente</button>
            </div>
          </div>}
        </div>
        {seleccion ? <DetalleLateral key={`${seleccion.canal}-${seleccion.nro_archivo}`} fila={seleccion} cerrar={() => setSeleccion(null)} /> : (
          <aside className="reportes-resultado p-5" aria-label="Detalle de presentación">
            <h3 className="m-0 text-base">Detalle de la presentación</h3>
            <p>Seleccioná una lista para ver su desglose por tipo de organismo.</p>
          </aside>
        )}
      </div>}
    </section>
  );
}
