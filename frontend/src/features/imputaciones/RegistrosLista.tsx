import { useEffect, useState } from 'react';
import { apiClient } from '../../services/api/client';
import { formatMoney } from '../../utils/formatters';
import { ESTADOS_CUOTA, GRUPOS_REGISTRO, filtrarRegistros, formularioImputacion, grupoRegistro, mesHaber } from './imputaciones';
import type { GrupoRegistro, ListaImputacion, RegistroLista } from './imputaciones';

const numero = new Intl.NumberFormat('es-AR');
const POR_PAGINA = 100;

/** Muestra una lista registro por registro, con la persona y el estado actual de su cuota. */
export function RegistrosLista({ base, archivo, lista, verCuenta }: {
  base: string;
  archivo: File;
  lista: ListaImputacion;
  verCuenta: (idPersona: number) => void;
}) {
  const [registros, setRegistros] = useState<RegistroLista[] | null>(null);
  const [error, setError] = useState('');
  const [grupo, setGrupo] = useState<GrupoRegistro | ''>('');
  const [buscar, setBuscar] = useState('');
  const [pagina, setPagina] = useState(1);
  const { huella } = lista;

  useEffect(() => {
    let vigente = true;
    apiClient<RegistroLista[]>(`${base}/registros`, { method: 'POST', body: formularioImputacion(archivo, { huella }) })
      .then(r => { if (vigente) setRegistros(r); })
      .catch((e: Error) => { if (vigente) setError(e.message); });
    return () => { vigente = false; };
  }, [base, archivo, huella]);

  if (error) return <div className="reportes-error mt-5" role="alert">{error}</div>;
  if (!registros) return <div className="reportes-vacio mt-5" role="status">Buscando a las personas de la lista {lista.numero}…</div>;

  const visibles = filtrarRegistros(registros, grupo, buscar);
  const paginas = Math.max(1, Math.ceil(visibles.length / POR_PAGINA));
  const total = visibles.reduce((suma, r) => suma + (r.importe_centavos ?? 0), 0);
  const filtros: [GrupoRegistro | '', string, number][] = [
    ['', 'Todos', registros.length],
    ...(Object.keys(GRUPOS_REGISTRO) as GrupoRegistro[]).map((g): [GrupoRegistro, string, number] =>
      [g, GRUPOS_REGISTRO[g].titulo, registros.filter(r => grupoRegistro(r) === g).length]),
  ];

  return (
    <section className="reportes-resultado mt-5" aria-label={`Registros de la lista ${lista.numero}`}>
      <div className="reportes-barra">
        <div>
          <h3>Lista {lista.numero}, registro por registro</h3>
          <p>{numero.format(visibles.length)} registros por {formatMoney(total)}. El estado de la cuota es el que tiene ahora CoopYa.</p>
        </div>
        <input type="search" aria-label="Buscar en la lista" placeholder="Persona, nombre, DNI, CBU o referencia" className="w-80 max-w-full"
          value={buscar} onChange={e => { setBuscar(e.target.value); setPagina(1); }} />
      </div>
      <div className="flex flex-wrap gap-2 px-5 pb-4" role="group" aria-label="Resultado del banco">
        {filtros.map(([g, titulo, cantidad]) => (
          <button key={g} type="button" aria-pressed={grupo === g} disabled={cantidad === 0} onClick={() => { setGrupo(g); setPagina(1); }}
            className={`cursor-pointer rounded-full border border-solid px-3 py-1 text-xs font-semibold ${grupo === g ? 'border-blue-600 bg-blue-50 text-blue-700' : 'border-slate-300 bg-white text-slate-600'}`}>
            {titulo}: {numero.format(cantidad)}
          </button>
        ))}
      </div>
      <div className="reportes-tabla [&_td]:px-3 [&_th]:px-3" tabIndex={0} aria-label="Registros de la lista">
        <table>
          <thead><tr>
            <th scope="col">Persona</th>
            <th scope="col">DNI</th>
            <th scope="col">Referencia</th>
            <th scope="col">CBU</th>
            <th scope="col">Resultado del banco</th>
            <th scope="col">Cuota en CoopYa</th>
            <th scope="col" className="reportes-numerico">Importe</th>
            <th scope="col"><span className="sr-only">Acciones</span></th>
          </tr></thead>
          <tbody>
            {visibles.slice((pagina - 1) * POR_PAGINA, pagina * POR_PAGINA).map(r => (
              <tr key={`${r.referencia}-${r.id_persona_banco}`}>
                <td>
                  {r.id_persona === null ? <span className="text-slate-500">El CBU no identifica a una persona en CoopYa</span> : <><strong>{r.id_persona}</strong> · {r.nombre || 'Sin nombre'}</>}
                  {r.id_persona !== r.id_persona_banco && <small className="block text-slate-500">El banco informó {r.id_persona_banco}</small>}
                </td>
                <td>{r.documento || '—'}</td>
                <td>{r.referencia}</td>
                <td>{r.cbu || '—'}</td>
                <td className="whitespace-normal">
                  <span className={`reportes-estado ${GRUPOS_REGISTRO[grupoRegistro(r)].clase}`}>{r.resultado || '—'}</span> {r.descripcion}
                </td>
                <td>{r.estado_cuota ? `${mesHaber(r.haber)} · ${ESTADOS_CUOTA[r.estado_cuota] ?? r.estado_cuota}` : '—'}</td>
                <td className="reportes-numerico">{r.importe_centavos === null ? '—' : formatMoney(r.importe_centavos)}</td>
                <td>{r.id_persona !== null && <BotonCuenta idPersona={r.id_persona} verCuenta={verCuenta} />}</td>
              </tr>
            ))}
            {visibles.length === 0 && <tr><td colSpan={8} className="reportes-sin-datos">Ningún registro coincide con la búsqueda.</td></tr>}
          </tbody>
        </table>
      </div>
      {paginas > 1 && (
        <div className="reportes-paginacion">
          <span>Página {pagina} de {paginas}</span>
          <div>
            <button type="button" disabled={pagina <= 1} onClick={() => setPagina(pagina - 1)}>Anterior</button>
            <button type="button" disabled={pagina >= paginas} onClick={() => setPagina(pagina + 1)}>Siguiente</button>
          </div>
        </div>
      )}
    </section>
  );
}

/** Abre la cuenta corriente de una persona sin salir de la imputación. */
export function BotonCuenta({ idPersona, verCuenta }: { idPersona: number; verCuenta: (idPersona: number) => void }) {
  return (
    <button type="button" className="cursor-pointer border-0 bg-transparent p-0 font-semibold text-blue-700 underline"
      aria-label={`Ver la cuenta corriente de ${idPersona}`} onClick={() => verCuenta(idPersona)}>Ver cuenta</button>
  );
}
