import { useEffect, useState } from 'react';
import { apiClient, apiFetchRaw } from '../../services/api/client';
import { formatMoney } from '../../utils/formatters';
import { ESTADOS_OPERACION, IDENTIFICACION, NO_PROCESADO, TIPOS_OPERACION, fechaBanco, fechaHora, mesHaber } from './imputaciones';
import type { Operacion, OperacionDetalle } from './imputaciones';

const RUTA = '/api/v1/imputaciones/historial';
const numero = new Intl.NumberFormat('es-AR');
const SIN_FILTROS = { desde: '', hasta: '', tipo: '', estado: '', buscar: '', repetidos: false };
type Filtros = typeof SIN_FILTROS;

/** Arma los parámetros con los filtros que tienen valor. */
function parametros(filtros: Filtros, pagina?: number): string {
  const datos = new URLSearchParams();
  for (const [campo, valor] of Object.entries(filtros)) if (valor) datos.set(campo, String(valor));
  if (pagina) datos.set('pagina', String(pagina));
  return datos.toString();
}

/** Guarda en el equipo un archivo de la API. */
async function descargar(ruta: string, nombre: string) {
  const respuesta = await apiFetchRaw(ruta);
  const url = URL.createObjectURL(await respuesta.blob());
  const enlace = document.createElement('a');
  enlace.href = url;
  enlace.download = nombre;
  enlace.click();
  URL.revokeObjectURL(url);
}

/** Muestra qué imputó el sistema, quién lo hizo y cómo terminó. Es de sólo lectura. */
export function HistorialImputaciones() {
  const [borrador, setBorrador] = useState(SIN_FILTROS);
  const [consulta, setConsulta] = useState({ filtros: SIN_FILTROS, pagina: 1 });
  const [datos, setDatos] = useState<{ total: number; por_pagina: number; operaciones: Operacion[] } | null>(null);
  const [detalle, setDetalle] = useState<OperacionDetalle | null>(null);
  const [error, setError] = useState('');
  const paginas = datos ? Math.max(1, Math.ceil(datos.total / datos.por_pagina)) : 1;

  useEffect(() => {
    let vigente = true;
    apiClient<NonNullable<typeof datos>>(`${RUTA}?${parametros(consulta.filtros, consulta.pagina)}`)
      .then(r => { if (vigente) { setDatos(r); setError(''); } })
      .catch((e: Error) => { if (vigente) setError(e.message); });
    return () => { vigente = false; };
  }, [consulta]);

  /** Ejecuta una acción y muestra su error, si lo hay. */
  async function intentar(accion: () => Promise<void>) {
    setError('');
    try {
      await accion();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'No se pudo completar la operación.');
    }
  }

  const abrir = (id: number) => intentar(async () => setDetalle(await apiClient<OperacionDetalle>(`${RUTA}/${id}`)));
  const verificar = (id: number) => intentar(async () => {
    await apiClient(`${RUTA}/${id}/verificar`, { method: 'POST' });
    setConsulta({ ...consulta });
    await abrir(id);
  });

  return <>
    <form className="reportes-filtros" onSubmit={e => { e.preventDefault(); setDetalle(null); setConsulta({ filtros: borrador, pagina: 1 }); }}>
      <label>Desde<input type="date" value={borrador.desde} onChange={e => setBorrador({ ...borrador, desde: e.target.value })} /></label>
      <label>Hasta<input type="date" value={borrador.hasta} onChange={e => setBorrador({ ...borrador, hasta: e.target.value })} /></label>
      <label>Tipo
        <select value={borrador.tipo} onChange={e => setBorrador({ ...borrador, tipo: e.target.value })}>
          <option value="">Todos</option>
          {Object.entries(TIPOS_OPERACION).map(([id, titulo]) => <option key={id} value={id}>{titulo}</option>)}
        </select>
      </label>
      <label>Estado
        <select value={borrador.estado} onChange={e => setBorrador({ ...borrador, estado: e.target.value })}>
          <option value="">Todos</option>
          {Object.entries(ESTADOS_OPERACION).map(([id, e]) => <option key={id} value={id}>{e.titulo}</option>)}
        </select>
      </label>
      <label>Lista o persona<input inputMode="numeric" pattern="[0-9]{1,9}" value={borrador.buscar} onChange={e => setBorrador({ ...borrador, buscar: e.target.value })} /></label>
      <label className="reportes-check"><input type="checkbox" checked={borrador.repetidos} onChange={e => setBorrador({ ...borrador, repetidos: e.target.checked })} />Sólo repetidos</label>
      <button type="submit" className="reportes-primario">Buscar</button>
      <button type="button" className="reportes-excel" disabled={!datos?.total}
        onClick={() => void intentar(() => descargar(`${RUTA}/exportar?${parametros(consulta.filtros)}`, 'HISTORIAL_IMPUTACIONES.csv'))}>Descargar para Excel</button>
    </form>
    {error && <div className="reportes-error" role="alert">{error}</div>}
    {datos && datos.total === 0 && <div className="reportes-vacio">No hay imputaciones para mostrar.</div>}
    {datos && datos.total > 0 && (
      <div className="reportes-resultado">
        <div className="reportes-tabla [&_td]:px-3 [&_th]:px-3" tabIndex={0} aria-label="Historial de imputaciones">
          <table>
            <thead><tr>
              <th scope="col">N.º</th><th scope="col">Fecha</th><th scope="col">Usuario</th><th scope="col">Sistema</th>
              <th scope="col">Tipo</th><th scope="col">Lista</th><th scope="col">Estado</th>
              <th scope="col" className="reportes-numerico">Registros</th><th scope="col" className="reportes-numerico">Cobrados</th>
              <th scope="col" className="reportes-numerico">Importe cobrado</th>
            </tr></thead>
            <tbody>
              {datos.operaciones.map(o => (
                <tr key={o.id}>
                  <td><button type="button" className="cursor-pointer border-0 bg-transparent p-0 font-semibold text-blue-700 underline" onClick={() => void abrir(o.id)}>{o.id}</button></td>
                  <td>{fechaHora(o.inicio)}</td>
                  <td>{o.usuario}</td>
                  <td>{o.entorno}</td>
                  <td>{TIPOS_OPERACION[o.tipo]}</td>
                  <td>{o.lista_coopya ?? o.lista_banco}{o.lista_coopya !== null && o.lista_coopya !== o.lista_banco && <small className="block text-slate-500">vino como {o.lista_banco}</small>}</td>
                  <td><span className={`reportes-estado ${ESTADOS_OPERACION[o.estado].clase}`}>{ESTADOS_OPERACION[o.estado].titulo}</span></td>
                  <td className="reportes-numerico">{numero.format(o.registros)}</td>
                  <td className="reportes-numerico">{numero.format(o.cobrados)}</td>
                  <td className="reportes-numerico">{formatMoney(o.cobrado_centavos)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="reportes-paginacion">
          <span>{numero.format(datos.total)} operaciones · página {consulta.pagina} de {paginas}</span>
          <div>
            <button type="button" disabled={consulta.pagina <= 1} onClick={() => setConsulta({ ...consulta, pagina: consulta.pagina - 1 })}>Anterior</button>
            <button type="button" disabled={consulta.pagina >= paginas} onClick={() => setConsulta({ ...consulta, pagina: consulta.pagina + 1 })}>Siguiente</button>
          </div>
        </div>
      </div>
    )}
    {detalle && (
      <section className="reportes-resultado p-5" aria-label={`Detalle de la operación ${detalle.id}`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="m-0 text-base">Operación {detalle.id} · {TIPOS_OPERACION[detalle.tipo]}</h3>
          <span className={`reportes-estado ${ESTADOS_OPERACION[detalle.estado].clase}`}>{ESTADOS_OPERACION[detalle.estado].titulo}</span>
        </div>
        <p><strong>Qué se hizo:</strong> {detalle.detalle}</p>
        <p><strong>CoopYa informó:</strong> {detalle.respuesta || 'Todavía no hay respuesta.'}</p>
        <p><strong>Archivo del banco:</strong> {detalle.archivo_nombre} <span className="break-all">(SHA-256 {detalle.archivo_sha256})</span></p>
        <div className="my-4 flex flex-wrap gap-3">
          <button type="button" className="reportes-excel" onClick={() => void intentar(() => descargar(`${RUTA}/${detalle.id}/archivo?version=original`, `OPERACION_${detalle.id}_ORIGINAL.txt`))}>Lo que mandó el banco</button>
          {detalle.tipo !== 'COBRO_MANUAL' && (
            <button type="button" className="reportes-excel" onClick={() => void intentar(() => descargar(`${RUTA}/${detalle.id}/archivo?version=enviado`, `OPERACION_${detalle.id}_ENVIADO.txt`))}>Lo que se cargó en CoopYa</button>
          )}
          {(detalle.estado === 'INCIERTA' || detalle.estado === 'EN_CURSO') && (
            <button type="button" className="reportes-primario" onClick={() => void verificar(detalle.id)}>Verificar en CoopYa</button>
          )}
        </div>
        <div className="reportes-tabla max-h-96 [&_td]:px-3 [&_th]:px-3" tabIndex={0} aria-label="Registros de la operación">
          <table>
            <thead><tr>
              <th scope="col">Referencia</th><th scope="col">Persona</th><th scope="col">Identificada por</th><th scope="col">CBU</th>
              <th scope="col">Vencimiento</th><th scope="col">Resultado</th><th scope="col">Haber</th><th scope="col">Movimiento</th>
              <th scope="col">También cobrado en</th><th scope="col" className="reportes-numerico">Importe</th>
            </tr></thead>
            <tbody>
              {detalle.movimientos.map(m => (
                <tr key={`${m.referencia}-${m.id_persona_banco}-${m.vencimiento}`}>
                  <td>{m.referencia}</td><td>{m.id_persona ?? '—'}</td>
                  <td>{m.identificado_por ? IDENTIFICACION[m.identificado_por] : '—'}</td><td>{m.cbu}</td>
                  <td>{fechaBanco(m.vencimiento)}</td><td>{m.resultado === NO_PROCESADO ? `${NO_PROCESADO} · agregado por el sistema` : m.resultado}</td><td>{mesHaber(m.haber)}</td>
                  <td>{m.id_movimiento ?? '—'}</td><td>{m.repetido_con || '—'}</td>
                  <td className="reportes-numerico">{formatMoney(m.importe_centavos)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    )}
  </>;
}
