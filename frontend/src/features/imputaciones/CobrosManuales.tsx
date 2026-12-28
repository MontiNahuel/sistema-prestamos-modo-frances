import { useState } from 'react';
import { formatMoney } from '../../utils/formatters';
import { ESTADOS_COBRO, IDENTIFICACION, fechaBanco, mesHaber } from './imputaciones';
import { BotonCuenta } from './RegistrosLista';
import type { CobroManual, EstadoCobro } from './imputaciones';

const numero = new Intl.NumberFormat('es-AR');
const MAX_FILAS = 300;

/** Muestra a qué persona y cuota va cada cobro sin presentación, y permite registrar los que están claros. */
export function CobrosManuales({ cobros, ocupado, cobrar, verCuenta }: {
  cobros: CobroManual[];
  ocupado: boolean;
  cobrar: (elegidos: CobroManual[]) => void;
  verCuenta: (idPersona: number) => void;
}) {
  const [estado, setEstado] = useState<EstadoCobro>(() =>
    (Object.keys(ESTADOS_COBRO) as EstadoCobro[]).find(e => cobros.some(c => c.estado === e)) ?? 'PARA_IMPUTAR');
  const [elegidas, setElegidas] = useState<ReadonlySet<string>>(new Set());
  const visibles = cobros.filter(c => c.estado === estado);
  const filas = visibles.slice(0, MAX_FILAS);
  const elegibles = estado === 'PARA_IMPUTAR';
  const elegidos = visibles.filter(c => elegidas.has(c.clave));
  const todas = visibles.length > 0 && elegidos.length === visibles.length;

  function alternar(clave: string) {
    const nuevas = new Set(elegidas);
    if (!nuevas.delete(clave)) nuevas.add(clave);
    setElegidas(nuevas);
  }

  if (cobros.length === 0) return <div className="reportes-vacio">Todos los cobros del archivo tienen su presentación en CoopYa.</div>;
  return (
    <div className="reportes-resultado">
      <div className="reportes-barra">
        <div>
          <h3>Cobros sin presentación en CoopYa</h3>
          <p>La persona se busca por CBU en CoopYa y, si no está, en la planilla. El pago va a una cuota impaga del mismo importe. También aparecen acá los que el banco cobró después de completar su lista.</p>
        </div>
        {elegibles && (
          <button type="button" className="reportes-primario" disabled={ocupado || elegidos.length === 0} onClick={() => cobrar(elegidos)}>
            Registrar {numero.format(elegidos.length)} ({formatMoney(elegidos.reduce((s, c) => s + c.importe_centavos, 0))})
          </button>
        )}
      </div>
      <div className="flex flex-wrap gap-2 px-5 pb-4" role="group" aria-label="Estado de los cobros">
        {(Object.keys(ESTADOS_COBRO) as EstadoCobro[]).map(e => {
          const propios = cobros.filter(c => c.estado === e);
          return (
            <button key={e} type="button" aria-pressed={estado === e} disabled={propios.length === 0} onClick={() => setEstado(e)}
              className={`cursor-pointer rounded-full border border-solid px-3 py-1 text-xs font-semibold ${estado === e ? 'border-blue-600 bg-blue-50 text-blue-700' : 'border-slate-300 bg-white text-slate-600'}`}>
              {ESTADOS_COBRO[e].titulo}: {numero.format(propios.length)} · {formatMoney(propios.reduce((s, c) => s + c.importe_centavos, 0))}
            </button>
          );
        })}
      </div>
      <div className="reportes-tabla [&_td]:px-3 [&_th]:px-3" tabIndex={0} aria-label="Cobros sin presentación">
        <table>
          <thead><tr>
            {elegibles && <th scope="col">
              <input type="checkbox" aria-label="Elegir todos" checked={todas} disabled={ocupado}
                onChange={() => setElegidas(new Set(todas ? [] : visibles.map(c => c.clave)))} />
            </th>}
            <th scope="col">Lista y referencia</th>
            <th scope="col">Vencimiento</th>
            <th scope="col">Persona</th>
            <th scope="col">Identificada por</th>
            <th scope="col">CBU</th>
            <th scope="col">Haber</th>
            <th scope="col" className="reportes-numerico">Importe</th>
            <th scope="col">También cobrado en</th>
            {!elegibles && <th scope="col">Motivo</th>}
          </tr></thead>
          <tbody>
            {filas.map(c => (
              <tr key={c.clave}>
                {elegibles && <td>
                  <input type="checkbox" aria-label={`Elegir ${c.referencia}`} checked={elegidas.has(c.clave)} disabled={ocupado} onChange={() => alternar(c.clave)} />
                </td>}
                <td>{c.referencia}</td>
                <td>{fechaBanco(c.vencimiento)}</td>
                <td>
                  {c.id_persona ? <><strong>{c.id_persona}</strong> · {c.nombre} <BotonCuenta idPersona={c.id_persona} verCuenta={verCuenta} /><small className="block text-slate-500">DNI {c.documento || '—'}</small></> : '—'}
                  {c.id_persona !== c.id_persona_banco && <small className="block text-slate-500">El banco informó {c.id_persona_banco}</small>}
                </td>
                <td>{c.identificado_por ? IDENTIFICACION[c.identificado_por] : '—'}</td>
                <td>{c.cbu}</td>
                <td>{mesHaber(c.haber)}</td>
                <td className="reportes-numerico">{formatMoney(c.importe_centavos)}</td>
                <td className="whitespace-normal">{c.repetido_con || '—'}</td>
                {!elegibles && <td className="min-w-60 whitespace-normal">{c.motivo}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {visibles.length > filas.length && (
        <div className="reportes-paginacion">Se muestran {MAX_FILAS} de {numero.format(visibles.length)}. «Elegir todos» incluye también los que no se ven.</div>
      )}
    </div>
  );
}
