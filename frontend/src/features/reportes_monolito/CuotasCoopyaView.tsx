import { useState } from 'react';
import type { FormEvent } from 'react';
import { apiClient, apiFetchRaw } from '../../services/api/client';
import { formatPesos } from '../../utils/formatters';
import { mesHaber } from '../imputaciones/imputaciones';
import { hoyArgentina } from '../reportes/reportes';
import { BANCOS, ESTADOS, SERVICIOS, filtrosIniciales, nombreExcel, resumenSeleccion, validarFiltros } from './cuotasCoopya';
import type { FiltrosCuotas, Opcion, PaginaCuotas } from './cuotasCoopya';

const URL_CUOTAS = '/api/v1/reportes/monolito/cuotas';
const numero = new Intl.NumberFormat('es-AR');
const pesos = (centavos: number) => formatPesos(centavos / 100);

/** Desplegable para tildar varias opciones. */
function SelectorMultiple({ titulo, opciones, elegidas, cambiar, deshabilitado }: {
  titulo: string;
  opciones: Opcion[];
  elegidas: string[];
  cambiar: (elegidas: string[]) => void;
  deshabilitado: boolean;
}) {
  return (
    <div className="flex flex-[1_1_180px] flex-col gap-[.4rem] text-[.8rem] font-semibold">
      <span>{titulo}</span>
      <details className="relative font-normal" onBlur={e => {
        if (!e.currentTarget.contains(e.relatedTarget)) e.currentTarget.open = false;
      }}>
        <summary className="box-border min-h-[40px] cursor-pointer rounded-[7px] border border-solid border-slate-300 bg-white p-[.65rem] text-slate-700" aria-label={`${titulo}: ${resumenSeleccion(opciones, elegidas)}`}>
          {resumenSeleccion(opciones, elegidas)}
        </summary>
        <div role="group" aria-label={titulo} tabIndex={-1} className="absolute left-0 top-full z-20 mt-1 min-w-full rounded-lg border border-solid border-slate-300 bg-white px-3 py-1 shadow-lg">
          {opciones.map(o => (
            <div key={o.id}>
              <label className={`!flex-row items-center !gap-2 whitespace-nowrap py-2 !font-normal ${o.proximamente ? 'text-slate-400' : 'cursor-pointer'}`}>
                <input type="checkbox" className="shrink-0 accent-blue-600" checked={elegidas.includes(o.id)} disabled={deshabilitado || o.proximamente}
                  onChange={e => cambiar(e.target.checked ? [...elegidas, o.id] : elegidas.filter(id => id !== o.id))} />
                {o.titulo}{o.proximamente && ' (próximamente)'}
              </label>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}

/** Muestra las cuotas de CoopYa por haber con el resultado de su cobro. */
export function CuotasCoopyaView() {
  const [filtros, setFiltros] = useState<FiltrosCuotas>(() => filtrosIniciales(hoyArgentina()));
  const [consultados, setConsultados] = useState<FiltrosCuotas | null>(null);
  const [resultado, setResultado] = useState<PaginaCuotas | null>(null);
  const [tarea, setTarea] = useState<'' | 'buscar' | 'excel'>('');
  const [error, setError] = useState('');
  const ocupado = tarea !== '';

  const cambiar = (cambios: Partial<FiltrosCuotas>) => setFiltros({ ...filtros, ...cambios });

  const buscar = async (consulta: FiltrosCuotas, pagina: number) => {
    const falta = validarFiltros(consulta);
    if (falta) {
      setError(falta);
      return;
    }
    setTarea('buscar');
    setError('');
    try {
      setResultado(await apiClient<PaginaCuotas>(URL_CUOTAS, { method: 'POST', body: JSON.stringify({ ...consulta, pagina }) }));
      setConsultados(consulta);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudieron consultar las cuotas.');
    } finally {
      setTarea('');
    }
  };

  const descargar = async (consulta: FiltrosCuotas) => {
    setTarea('excel');
    setError('');
    try {
      const respuesta = await apiFetchRaw(`${URL_CUOTAS}/excel`, { method: 'POST', body: JSON.stringify(consulta) });
      const url = URL.createObjectURL(await respuesta.blob());
      const enlace = document.createElement('a');
      enlace.href = url;
      enlace.download = nombreExcel(consulta);
      enlace.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo generar el Excel.');
    } finally {
      setTarea('');
    }
  };

  const consultar = (e: FormEvent) => {
    e.preventDefault();
    void buscar(filtros, 1);
  };

  return (
    <section className="reportes" aria-label="Cuotas por haber">
      <div className="mb-5">
        <h2>Cuotas por haber</h2>
        <p>Una fila por cuota, con lo que respondió el banco. Sale de CoopYa en el momento y no modifica nada.</p>
      </div>
      <form className="reportes-filtros" onSubmit={consultar} aria-label="Filtros de cuotas">
        <SelectorMultiple titulo="Servicio" opciones={SERVICIOS} elegidas={filtros.servicios} deshabilitado={ocupado} cambiar={servicios => cambiar({ servicios })} />
        <SelectorMultiple titulo="Banco" opciones={BANCOS} elegidas={filtros.bancos} deshabilitado={ocupado} cambiar={bancos => cambiar({ bancos })} />
        <SelectorMultiple titulo="Estado" opciones={ESTADOS} elegidas={filtros.estados} deshabilitado={ocupado} cambiar={estados => cambiar({ estados })} />
        <label>Haber desde
          <input type="month" required value={filtros.haber_desde} disabled={ocupado} onChange={e => cambiar({ haber_desde: e.target.value })} />
        </label>
        <label>Haber hasta
          <input type="month" required value={filtros.haber_hasta} disabled={ocupado} onChange={e => cambiar({ haber_hasta: e.target.value })} />
        </label>
        <label className="reportes-busqueda">Persona (opcional)
          <input type="search" maxLength={80} placeholder="ID, DNI, apellido o nombre" value={filtros.buscar} disabled={ocupado} onChange={e => cambiar({ buscar: e.target.value })} />
        </label>
        <div className="flex items-end gap-2">
          <button type="submit" className="reportes-primario" disabled={ocupado}>{tarea === 'buscar' ? 'Buscando...' : 'Buscar'}</button>
          <button type="button" className="reportes-excel" disabled={!resultado?.total || !consultados || ocupado} onClick={() => consultados && void descargar(consultados)}>
            {tarea === 'excel' ? 'Generando...' : 'Descargar Excel'}
          </button>
        </div>
      </form>

      {error && <div className="reportes-error" role="alert">{error}</div>}
      {tarea === 'buscar' && !resultado && <div className="reportes-vacio" role="status">Consultando cuotas en CoopYa...</div>}
      {resultado && !resultado.total && <div className="reportes-vacio" role="status">No hay cuotas para los filtros elegidos.</div>}
      {resultado && consultados && resultado.total > 0 && <>
        <div className="reportes-resumen">
          {resultado.totales.map(t => (
            <div key={t.estado}>
              <span>{ESTADOS.find(e => e.id === t.estado)?.titulo}</span>
              <strong>{numero.format(t.cuotas)}</strong>
              <span>{pesos(t.cobrado_centavos || t.importe_centavos)}</span>
            </div>
          ))}
        </div>
        <div className="reportes-resultado">
          <div className="reportes-barra">
            <div>
              <h3>Cuota Social · haber {mesHaber(consultados.haber_desde)}{consultados.haber_hasta !== consultados.haber_desde && ` a ${mesHaber(consultados.haber_hasta)}`}</h3>
              <p role="status">{numero.format(resultado.total)} cuotas, una por fila. No incluye las que sólo se presentaron por otro banco.</p>
            </div>
          </div>
          <div className="reportes-tabla" tabIndex={0} aria-label="Resultados de cuotas" aria-busy={tarea === 'buscar'}>
            <table>
              <thead>
                <tr>{['ID persona', 'Apellido', 'Nombre', 'DNI', 'Haber', 'Estado', 'Importe', 'Cobrado', 'CBU', 'Lista', 'Vencimiento', 'Motivo', 'Envíos'].map(t => <th key={t} scope="col">{t}</th>)}</tr>
              </thead>
              <tbody>
                {resultado.filas.map(f => {
                  const estado = ESTADOS.find(e => e.id === f.estado);
                  return (
                    <tr key={`${f.id_persona}-${f.haber}`}>
                      <td>{f.id_persona}</td>
                      <td>{f.apellido || '—'}</td>
                      <td>{f.nombre || '—'}</td>
                      <td>{f.documento || '—'}</td>
                      <td>{mesHaber(f.haber)}</td>
                      <td><span className={`whitespace-nowrap rounded-full px-2 py-1 text-xs font-semibold ${estado?.clase}`}>{estado?.titulo}</span></td>
                      <td className="reportes-numerico">{pesos(f.importe_centavos)}</td>
                      <td className="reportes-numerico">{f.cobrado_centavos ? pesos(f.cobrado_centavos) : '—'}</td>
                      <td>{f.cbu || '—'}</td>
                      <td>{f.lista ?? '—'}</td>
                      <td>{f.vencimiento ? f.vencimiento.split('-').reverse().join('/') : '—'}</td>
                      <td>{f.motivo || '—'}</td>
                      <td>{f.envios || '—'}{f.sin_responder > 0 && f.estado !== 'ESPERANDO' && ` (${f.sin_responder} sin responder)`}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {resultado.paginas > 1 && (
            <div className="reportes-paginacion">
              <span>Página {numero.format(resultado.pagina)} de {numero.format(resultado.paginas)}</span>
              <div>
                <button type="button" disabled={ocupado || resultado.pagina === 1} onClick={() => void buscar(consultados, resultado.pagina - 1)}>Anterior</button>
                <button type="button" disabled={ocupado || resultado.pagina === resultado.paginas} onClick={() => void buscar(consultados, resultado.pagina + 1)}>Siguiente</button>
              </div>
            </div>
          )}
        </div>
      </>}
    </section>
  );
}
