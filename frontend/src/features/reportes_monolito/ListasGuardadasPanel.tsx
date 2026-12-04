import { useEffect, useState } from 'react';
import {
  BANCOS_FILTRO_MASIVO,
  buscarListasGuardadas,
  descargarListaVersion,
  listarUsuariosListas,
} from './filtrosMasivosApi';
import type {
  BancoFiltroMasivo,
  ListaGuardadaItem,
  UsuarioListaGuardada,
} from './filtrosMasivosApi';

interface Props {
  idVersionSeleccionada: number | null;
  cargandoBase: boolean;
  onSeleccionarBase: (lista: ListaGuardadaItem) => void;
  onCerrar: () => void;
}

function formatearFechaHora(iso: string | null): string {
  if (!iso) return '-';
  const fecha = new Date(iso);
  if (Number.isNaN(fecha.getTime())) return iso;
  return fecha.toLocaleString('es-AR', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function ListasGuardadasPanel({
  idVersionSeleccionada,
  cargandoBase,
  onSeleccionarBase,
  onCerrar,
}: Props) {
  const [usuarios, setUsuarios] = useState<UsuarioListaGuardada[]>([]);
  const [usuarioId, setUsuarioId] = useState<string>('');
  const [banco, setBanco] = useState<BancoFiltroMasivo | ''>('');
  const [texto, setTexto] = useState('');
  const [pagina, setPagina] = useState(1);
  const [listas, setListas] = useState<ListaGuardadaItem[]>([]);
  const [total, setTotal] = useState(0);
  const [porPagina, setPorPagina] = useState(10);
  const [cargando, setCargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [descargandoId, setDescargandoId] = useState<number | null>(null);

  const cargar = async (pag: number) => {
    setCargando(true);
    setError(null);
    try {
      const res = await buscarListasGuardadas({
        usuario_id: usuarioId ? Number(usuarioId) : null,
        banco: banco || null,
        texto,
        pagina: pag,
      });
      setListas(res.listas);
      setTotal(res.total);
      setPagina(res.pagina);
      setPorPagina(res.por_pagina);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudieron buscar las listas.');
    } finally {
      setCargando(false);
    }
  };

  useEffect(() => {
    void listarUsuariosListas()
      .then(setUsuarios)
      .catch(() => {});
    void cargar(1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const totalPaginas = Math.max(1, Math.ceil(total / porPagina));

  const handleDescargar = async (lista: ListaGuardadaItem) => {
    setDescargandoId(lista.id);
    setError(null);
    try {
      await descargarListaVersion(lista.id, `${lista.banco}_${lista.usuario}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo descargar la lista.');
    } finally {
      setDescargandoId(null);
    }
  };

  return (
    <div className="rounded-xl border border-blue-200 bg-white p-5 shadow-sm">
      <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="m-0 text-base font-bold text-slate-900">
            Listas guardadas en el monolito
          </h3>
          <p className="m-0 text-xs text-slate-500">
            Podés elegir cualquier lista visible (propia o de otro usuario) como base para agregarle
            nuevas personas y guardarla como tu lista vigente.
          </p>
        </div>
        <button
          type="button"
          onClick={onCerrar}
          className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          Cerrar
        </button>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          void cargar(1);
        }}
        className="mb-4 grid grid-cols-1 gap-3 sm:grid-cols-4"
      >
        <select
          value={usuarioId}
          onChange={(e) => setUsuarioId(e.target.value)}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800"
        >
          <option value="">Todos los usuarios</option>
          {usuarios.map((u) => (
            <option key={u.id} value={u.id}>
              {u.usuario}
            </option>
          ))}
        </select>

        <select
          value={banco}
          onChange={(e) => setBanco(e.target.value as BancoFiltroMasivo | '')}
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800"
        >
          <option value="">Todos los bancos</option>
          {BANCOS_FILTRO_MASIVO.map((b) => (
            <option key={b.value} value={b.value}>
              {b.label}
            </option>
          ))}
        </select>

        <input
          type="text"
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
          placeholder="Buscar por descripción..."
          className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800"
        />

        <button
          type="submit"
          disabled={cargando}
          className="cursor-pointer rounded-lg bg-blue-600 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
        >
          {cargando ? 'Buscando...' : 'Buscar'}
        </button>
      </form>

      {error && (
        <div className="mb-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
          {error}
        </div>
      )}

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
              <th className="px-3 py-2">Estado</th>
              <th className="px-3 py-2">Usuario</th>
              <th className="px-3 py-2">Banco</th>
              <th className="px-3 py-2">Fecha</th>
              <th className="px-3 py-2">Descripción</th>
              <th className="px-3 py-2 text-right">Personas</th>
              <th className="px-3 py-2 text-right">Acciones</th>
            </tr>
          </thead>
          <tbody>
            {listas.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-3 py-6 text-center text-slate-400">
                  {cargando ? 'Cargando listas...' : 'No se encontraron listas guardadas.'}
                </td>
              </tr>
            ) : (
              listas.map((l) => {
                const esBase = idVersionSeleccionada === l.id;
                return (
                  <tr
                    key={l.id}
                    className={`border-b border-slate-100 ${esBase ? 'bg-blue-50/70' : 'hover:bg-slate-50'}`}
                  >
                    <td className="px-3 py-2">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${
                          l.es_vigente
                            ? 'bg-emerald-100 text-emerald-800'
                            : 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {l.es_vigente ? 'Vigente' : 'Anterior'}
                      </span>
                    </td>
                    <td className="px-3 py-2 font-medium text-slate-800">
                      {l.usuario}
                      {l.es_propia && (
                        <span className="ml-1 text-xs text-blue-600">(vos)</span>
                      )}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-slate-700">{l.banco}</td>
                    <td className="px-3 py-2 text-xs text-slate-600">
                      {formatearFechaHora(l.fecha)}
                    </td>
                    <td className="px-3 py-2 text-slate-700">
                      {l.descripcion || <span className="italic text-slate-400">Sin descripción</span>}
                    </td>
                    <td className="px-3 py-2 text-right font-semibold tabular-nums text-slate-900">
                      {l.cantidad.toLocaleString('es-AR')}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        <button
                          type="button"
                          disabled={descargandoId === l.id}
                          onClick={() => void handleDescargar(l)}
                          className="cursor-pointer rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                        >
                          {descargandoId === l.id ? '...' : 'Excel'}
                        </button>
                        <button
                          type="button"
                          disabled={cargandoBase}
                          onClick={() => onSeleccionarBase(l)}
                          className={`cursor-pointer rounded-md px-2.5 py-1 text-xs font-semibold ${
                            esBase
                              ? 'bg-blue-700 text-white'
                              : 'bg-blue-600 text-white hover:bg-blue-700'
                          } disabled:opacity-50`}
                        >
                          {esBase ? 'Base activa' : 'Usar como base'}
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-3 flex items-center justify-between text-xs text-slate-600">
        <span>
          Total: <strong>{total}</strong> listas · Página {pagina} de {totalPaginas}
        </span>
        <div className="flex gap-2">
          <button
            type="button"
            disabled={pagina <= 1 || cargando}
            onClick={() => void cargar(pagina - 1)}
            className="cursor-pointer rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
          >
            Anterior
          </button>
          <button
            type="button"
            disabled={pagina >= totalPaginas || cargando}
            onClick={() => void cargar(pagina + 1)}
            className="cursor-pointer rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
          >
            Siguiente
          </button>
        </div>
      </div>
    </div>
  );
}
