import { useState } from 'react';
import { apiClient, apiFetchRaw } from '../../services/api/client';
import { formatMoney } from '../../utils/formatters';
import { CuentaCorrienteModal } from '../../components/personas/CuentaCorrienteModal';
import { getCuentaCorriente } from '../../services/api/personasApi';
import type { CuentaCorrienteResumen } from '../../types/persona';
import { CobrosManuales } from './CobrosManuales';
import { HistorialImputaciones } from './HistorialImputaciones';
import { RegistrosLista } from './RegistrosLista';
import {
  BANCOS_IMPUTACION, COBROS_POR_ENVIO, ESTADOS_IMPUTACION, enGrupos, fechaBanco, formularioImputacion, nombreDescarga,
  nombreDestino, sePuedeImputar, textoConfirmacion, textoConfirmacionCobros,
} from './imputaciones';
import type {
  AnalisisImputacion, BancoImputacion, CobroManual, ListaImputacion, ResultadoCobros, ResultadoImputacion,
} from './imputaciones';
import '../reportes/reportes.css';

const numero = new Intl.NumberFormat('es-AR');

const VISTAS = { listas: 'Listas', cobros: 'Cobros manuales', historial: 'Historial' };
type Vista = keyof typeof VISTAS;

/** Devuelve un mensaje legible para cualquier error de la API. */
function mensajeError(error: unknown): string {
  return error instanceof Error && error.message ? error.message : 'No se pudo completar la operación.';
}

/** Muestra el control de una lista y permite descargarla o imputarla. */
function DetalleLista({ lista, ocupado, completar, setCompletar, descargar, imputar }: {
  lista: ListaImputacion;
  ocupado: boolean;
  completar: boolean;
  setCompletar: (completar: boolean) => void;
  descargar: () => void;
  imputar: () => void;
}) {
  const estado = ESTADOS_IMPUTACION[lista.estado];
  return (
    <aside className="reportes-resultado p-5 lg:mt-0" aria-label={`Detalle de la lista ${lista.numero}`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="m-0 text-base">Lista {lista.numero}</h3>
        <span className={`reportes-estado ${estado.clase}`}>{estado.titulo}</span>
      </div>
      <p>{estado.ayuda}</p>
      {lista.motivos.length > 0 && (
        <ul className="my-3 list-disc pl-5 text-sm text-slate-700">
          {lista.motivos.map(motivo => <li key={motivo}>{motivo}</li>)}
        </ul>
      )}
      {lista.estado === 'INCOMPLETA' && (
        <label className="my-4 block text-sm font-semibold text-slate-700">Registros sin respuesta del banco
          <select className="mt-1 block w-full rounded-md border border-solid border-slate-300 bg-white px-3 py-2 font-normal" value={completar ? 'NP' : ''} disabled={ocupado} onChange={e => setCompletar(e.target.value === 'NP')}>
            <option value="">No enviarlos (carga parcial)</option>
            <option value="NP">Completarlos como no procesados (NP)</option>
          </select>
          <small className="mt-1 block font-normal text-slate-500">
            {completar ? 'La lista entra entera. CoopYa no permite cambiar después esos registros.' : 'Se envía sólo lo que respondió el banco. Si CoopYa no acepta cargas parciales, la rechaza sin cambiar nada.'}
          </small>
        </label>
      )}
      <div className="my-4 flex flex-wrap gap-3">
        <button type="button" className="reportes-excel" disabled={ocupado} onClick={descargar}>Descargar TXT del banco</button>
        {sePuedeImputar(lista) && (
          <button type="button" className="reportes-primario" disabled={ocupado} onClick={imputar}>
            {lista.estado === 'LISTA' ? 'Imputar en CoopYa' : !completar ? 'Imputar lo recibido' : `Completar ${numero.format(lista.sin_respuesta.length)} e imputar`}
          </button>
        )}
      </div>
      <h4 className="mb-2 mt-5 text-sm">Respuesta del banco</h4>
      <div className="reportes-tabla" tabIndex={0} aria-label="Resultados informados por el banco">
        <table>
          <thead><tr>
            <th scope="col">Resultado</th>
            <th scope="col" className="reportes-numerico">Registros</th>
            <th scope="col" className="reportes-numerico">Importe</th>
          </tr></thead>
          <tbody>
            {lista.resultados.map(r => (
              <tr key={r.codigo}>
                <td className="whitespace-normal"><strong>{r.codigo}</strong> · {r.descripcion}</td>
                <td className="reportes-numerico">{numero.format(r.registros)}</td>
                <td className="reportes-numerico">{formatMoney(r.importe_centavos)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </aside>
  );
}

/** Separa la respuesta general del banco por lista, la controla y la imputa en CoopYa. */
export function ImputacionPanel() {
  const [banco, setBanco] = useState<BancoImputacion>('icbc');
  const [archivo, setArchivo] = useState<File | null>(null);
  const [analisis, setAnalisis] = useState<AnalisisImputacion | null>(null);
  const [planilla, setPlanilla] = useState<File | null>(null);
  const [vista, setVista] = useState<Vista>('listas');
  const [seleccion, setSeleccion] = useState<string | null>(null);
  const [avisoCobros, setAvisoCobros] = useState<{ bien: boolean; texto: string } | null>(null);
  const [completar, setCompletar] = useState(false);
  const [cuenta, setCuenta] = useState<CuentaCorrienteResumen | null>(null);
  const [tarea, setTarea] = useState('');
  const [error, setError] = useState('');
  const [resultado, setResultado] = useState<(ResultadoImputacion & { lista: number }) | null>(null);
  const ocupado = tarea !== '';
  const lista = analisis?.listas.find(l => l.huella === seleccion);
  const base = `/api/v1/imputaciones/${banco}`;

  /** Descarta lo consultado cuando cambia el banco o el archivo. */
  function reiniciar(nuevo: File | null) {
    setArchivo(nuevo);
    setAnalisis(null);
    setSeleccion(null);
    setResultado(null);
    setAvisoCobros(null);
    setError('');
  }

  /** Ejecuta una operación por vez y muestra su error, si lo hay. */
  async function ejecutar(texto: string, operacion: () => Promise<void>) {
    setTarea(texto);
    setError('');
    try {
      await operacion();
    } catch (err) {
      setError(mensajeError(err));
    } finally {
      setTarea('');
    }
  }

  /** Consulta el estado actual de cada lista del archivo. */
  async function consultar(elegido: File) {
    setAnalisis(await apiClient<AnalisisImputacion>(`${base}/analizar`, {
      method: 'POST', body: formularioImputacion(elegido, { planilla }),
    }));
  }

  /** Descarga una lista en TXT o todas en un ZIP. */
  function descargar(elegido: File, nroLista?: number) {
    void ejecutar('Preparando la descarga…', async () => {
      const respuesta = await apiFetchRaw(`${base}/descargar`, {
        method: 'POST', body: formularioImputacion(elegido, { lista: nroLista }),
      });
      const url = URL.createObjectURL(await respuesta.blob());
      const enlace = document.createElement('a');
      enlace.href = url;
      enlace.download = nombreDescarga(nroLista);
      enlace.click();
      URL.revokeObjectURL(url);
    });
  }

  /** Pide a CoopYa la cuenta corriente de una persona y la muestra. No modifica datos. */
  function verCuenta(idPersona: number) {
    void ejecutar(`Consultando la cuenta corriente de ${idPersona} en CoopYa…`, async () => setCuenta(await getCuentaCorriente(idPersona)));
  }

  /** Imputa y vuelve a consultar siempre: el estado anterior ya no sirve. */
  async function imputarYConsultar(elegido: File, operacion: () => Promise<void>) {
    setResultado(null);
    setAvisoCobros(null);
    let fallo: unknown;
    try {
      await operacion();
    } catch (err) {
      fallo = err;
    }
    try {
      await consultar(elegido);
    } catch (err) {
      setAnalisis(null);
      fallo ??= err;
    }
    if (fallo) throw fallo;
  }

  /** Confirma e imputa una lista. */
  function imputar(elegido: File, elegida: ListaImputacion, { destino }: AnalisisImputacion) {
    if (!window.confirm(textoConfirmacion(elegida, destino, completar))) return;
    void ejecutar(`Imputando la lista ${elegida.numero} en CoopYa. No cierres esta pantalla…`, () => imputarYConsultar(elegido, async () => {
      const respuesta = await apiClient<ResultadoImputacion>(`${base}/imputar`, {
        method: 'POST', body: formularioImputacion(elegido, { huella: elegida.huella, base: destino.base, completar }),
      });
      setResultado({ ...respuesta, lista: elegida.numero });
    }));
  }

  /** Confirma y registra cobros manuales en tandas; se detiene ante el primero sin confirmar. */
  function cobrar(elegido: File, cobros: CobroManual[], { destino }: AnalisisImputacion) {
    if (!window.confirm(textoConfirmacionCobros(cobros, destino))) return;
    void ejecutar('Registrando cobros en CoopYa. No cierres esta pantalla…', () => imputarYConsultar(elegido, async () => {
      let hechos = 0;
      const avisos: string[] = [];
      try {
        for (const grupo of enGrupos(cobros, COBROS_POR_ENVIO)) {
          setTarea(`Registrando cobros en CoopYa: ${hechos} de ${cobros.length}. No cierres esta pantalla…`);
          const { resultados, detenido } = await apiClient<ResultadoCobros>(`${base}/cobros/imputar`, {
            method: 'POST', body: formularioImputacion(elegido, { planilla, base: destino.base, claves: grupo.map(c => c.clave) }),
          });
          hechos += resultados.filter(r => r.estado === 'APLICADA').length;
          avisos.push(...resultados.filter(r => r.estado !== 'APLICADA').map(r => r.mensaje));
          if (detenido) {
            avisos.push('Se detuvo para que lo revises en el historial antes de seguir.');
            break;
          }
        }
      } finally {
        setAvisoCobros({
          bien: hechos === cobros.length,
          texto: [`${numero.format(hechos)} de ${numero.format(cobros.length)} cobros registrados.`, ...new Set(avisos)].join(' '),
        });
      }
    }));
  }

  return (
    <section className="reportes" aria-labelledby="imputacion-titulo">
      <div className="reportes-encabezado">
        <div>
          <h2 id="imputacion-titulo">Imputación</h2>
          <p>Separá la respuesta general del banco, controlala contra lo enviado e imputala en CoopYa. Todo queda en el historial.</p>
        </div>
        <div className="flex flex-wrap gap-2" role="group" aria-label="Secciones de imputación">
          {(Object.keys(VISTAS) as Vista[]).map(v => (
            <button key={v} type="button" aria-pressed={vista === v} disabled={ocupado} onClick={() => setVista(v)}
              className={`cursor-pointer rounded-md border border-solid px-4 py-2 text-sm font-semibold ${vista === v ? 'border-blue-600 bg-blue-600 text-white' : 'border-slate-300 bg-white text-slate-700'}`}>
              {VISTAS[v]}
            </button>
          ))}
        </div>
      </div>
      {vista === 'historial' && <HistorialImputaciones />}
      <div hidden={vista === 'historial'}>
      <form className="reportes-filtros" onSubmit={e => {
        e.preventDefault();
        if (!archivo) return;
        setResultado(null);
        setAvisoCobros(null);
        setSeleccion(null);
        setAnalisis(null);
        void ejecutar('Controlando las listas…', () => consultar(archivo));
      }}>
        <label>Banco
          <select value={banco} disabled={ocupado} onChange={e => { setBanco(e.target.value as BancoImputacion); reiniciar(null); }}>
            {Object.entries(BANCOS_IMPUTACION).map(([id, b]) => <option key={id} value={id}>{b.nombre}</option>)}
          </select>
        </label>
        <label className="reportes-busqueda">{BANCOS_IMPUTACION[banco].archivo}
          <input key={banco} type="file" accept=".txt,text/plain" disabled={ocupado} onChange={e => reiniciar(e.target.files?.[0] ?? null)} />
        </label>
        <label className="reportes-busqueda">Planilla de cuotas sociales (opcional)
          <input type="file" accept=".xlsx" disabled={ocupado} title="Sólo se usa para los CBU que no están en CoopYa" onChange={e => { setPlanilla(e.target.files?.[0] ?? null); setAnalisis(null); }} />
        </label>
        <button type="submit" className="reportes-primario" disabled={!archivo || ocupado}>Separar y controlar</button>
        {archivo && analisis && (
          <button type="button" className="reportes-excel" disabled={ocupado} onClick={() => descargar(archivo)}>Descargar todas (ZIP)</button>
        )}
      </form>
      {error && <div className="reportes-error" role="alert">{error}</div>}
      {tarea && <div className="reportes-advertencia" role="status">{tarea}</div>}
      {resultado && (
        <div className={resultado.completa ? 'mb-4 rounded-lg border border-green-200 bg-green-50 p-4 text-green-800' : 'reportes-advertencia'} role="status">
          <strong>Lista {resultado.lista}: {resultado.completa ? 'imputada' : 'cargada con diferencias, revisala en CoopYa'}.</strong>
          {' '}{numero.format(resultado.respuestas)} respuestas cargadas y {numero.format(resultado.imputados)} movimientos imputados.
          {resultado.mensaje && <p>CoopYa informó: {resultado.mensaje}</p>}
        </div>
      )}
      {avisoCobros && (
        <div className={avisoCobros.bien ? 'mb-4 rounded-lg border border-green-200 bg-green-50 p-4 text-green-800' : 'reportes-advertencia'} role="status">{avisoCobros.texto}</div>
      )}
      {analisis && (
        <div className={analisis.destino.produccion ? 'reportes-error' : 'reportes-notas mb-4'}>
          <strong>Se imputa en CoopYa {nombreDestino(analisis.destino)}.</strong>
        </div>
      )}
      {!analisis && !ocupado && !error && <div className="reportes-vacio">Elegí el archivo que descargaste del banco para ver sus listas.</div>}
      {archivo && analisis && <>
        <div className="reportes-resumen">
          <div><span>Listas en el archivo</span><strong>{numero.format(new Set(analisis.listas.map(l => l.numero_banco)).size)}</strong></div>
          <div><span>Listas para imputar</span><strong>{numero.format(analisis.listas.filter(sePuedeImputar).length)}</strong></div>
          <div><span>Cobros manuales para imputar</span><strong>{numero.format(analisis.cobros.filter(c => c.estado === 'PARA_IMPUTAR').length)}</strong></div>
          <div><span>Cobrado ({numero.format(analisis.cobrados)} registros)</span><strong>{formatMoney(analisis.cobrado_centavos)}</strong></div>
        </div>
        {vista === 'cobros' && <CobrosManuales key={analisis.cobros.map(c => c.estado).join()} cobros={analisis.cobros} ocupado={ocupado} verCuenta={verCuenta} cobrar={elegidos => cobrar(archivo, elegidos, analisis)} />}
        {vista === 'listas' && <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(340px,36%)]">
          <div className="reportes-resultado min-w-0">
            <div className="reportes-barra"><h3>Listas encontradas</h3></div>
            <div className="reportes-tabla [&_td]:px-3 [&_th]:px-3" tabIndex={0} aria-label="Listas encontradas en el archivo">
              <table>
                <thead><tr>
                  <th scope="col">Lista</th>
                  <th scope="col">Estado</th>
                  <th scope="col">Vencimiento</th>
                  <th scope="col" className="reportes-numerico">Enviados</th>
                  <th scope="col" className="reportes-numerico">Recibidos</th>
                  <th scope="col" className="reportes-numerico">Cobrados</th>
                  <th scope="col" className="reportes-numerico">Importe cobrado</th>
                </tr></thead>
                <tbody>
                  {analisis.listas.map(l => (
                    <tr key={l.huella} className={`cursor-pointer hover:[&>td]:bg-blue-50 ${l.huella === seleccion ? '[&>td]:bg-blue-100' : ''}`} onClick={() => setSeleccion(l.huella)}>
                      <td>
                        <button type="button" aria-pressed={l.huella === seleccion} className="cursor-pointer border-0 bg-transparent p-0 font-semibold text-blue-700 underline" onClick={e => { e.stopPropagation(); setSeleccion(l.huella); }}>{l.numero}</button>
                        {l.numero !== l.numero_banco && <small className="block text-slate-500">vino como {l.numero_banco}</small>}
                      </td>
                      <td><span className={`reportes-estado ${ESTADOS_IMPUTACION[l.estado].clase}`}>{ESTADOS_IMPUTACION[l.estado].titulo}</span></td>
                      <td>{l.vencimientos.map(fechaBanco).join(', ')}</td>
                      <td className="reportes-numerico">{l.enviados == null ? '—' : numero.format(l.enviados)}</td>
                      <td className="reportes-numerico">{numero.format(l.recibidos)}</td>
                      <td className="reportes-numerico">{numero.format(l.cobrados)}</td>
                      <td className="reportes-numerico">{formatMoney(l.cobrado_centavos)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
          {lista ? (
            <DetalleLista lista={lista} ocupado={ocupado} completar={completar} setCompletar={setCompletar} descargar={() => descargar(archivo, lista.numero_banco)} imputar={() => imputar(archivo, lista, analisis)} />
          ) : (
            <aside className="reportes-resultado p-5 lg:mt-0" aria-label="Detalle de la lista">
              <h3 className="m-0 text-base">Detalle de la lista</h3>
              <p>Seleccioná una lista para ver sus rechazos, descargarla o imputarla.</p>
            </aside>
          )}
        </div>}
        {vista === 'listas' && lista && (
          <RegistrosLista key={`${lista.huella}-${lista.estado}`} base={base} archivo={archivo} lista={lista} verCuenta={verCuenta} />
        )}
      </>}
      </div>
      <CuentaCorrienteModal isOpen={cuenta !== null} cc={cuenta} tabInicial="movimientos" onClose={() => setCuenta(null)} />
    </section>
  );
}
