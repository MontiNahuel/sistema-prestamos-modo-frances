import { useEffect, useMemo, useState } from 'react';
import { AgregarRegistrosPanel } from './AgregarRegistrosPanel';
import {
  agregarRegistrosLista,
  BANCOS_FILTRO_MASIVO,
  descargarListaActual,
  obtenerListaActual,
  obtenerPersonasVersion,
} from './filtrosMasivosApi';
import type {
  AgregarRegistrosResponse,
  BancoFiltroMasivo,
  ListaActualResponse,
  ListaGuardadaItem,
  PersonaListaItem,
} from './filtrosMasivosApi';
import { ListasGuardadasPanel } from './ListasGuardadasPanel';

interface BaseVersionActiva {
  lista: ListaGuardadaItem;
  id_personas: number[];
  activas: number;
  inactivas: number;
  personas: PersonaListaItem[];
}

const FILAS_POR_PAGINA = 50;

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

export function ReportesMonolitoPanel() {
  const [banco, setBanco] = useState<BancoFiltroMasivo>('BAPRO');
  const [listaActual, setListaActual] = useState<ListaActualResponse | null>(null);
  const [cargandoActual, setCargandoActual] = useState(false);
  const [mostrarGuardadas, setMostrarGuardadas] = useState(false);
  const [baseVersion, setBaseVersion] = useState<BaseVersionActiva | null>(null);
  const [cargandoBaseVersion, setCargandoBaseVersion] = useState(false);

  const [subiendo, setSubiendo] = useState(false);
  const [descargando, setDescargando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ultimoResultado, setUltimoResultado] = useState<AgregarRegistrosResponse | null>(null);

  const [busquedaTabla, setBusquedaTabla] = useState('');
  const [paginaTabla, setPaginaTabla] = useState(1);

  const cargarActual = async (bancoObjetivo: BancoFiltroMasivo) => {
    setCargandoActual(true);
    setError(null);
    try {
      const res = await obtenerListaActual(bancoObjetivo);
      setListaActual(res);
      setPaginaTabla(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo cargar la lista actual.');
      setListaActual(null);
    } finally {
      setCargandoActual(false);
    }
  };

  useEffect(() => {
    void cargarActual(banco);
  }, [banco]);

  const handleCambiarBanco = (nuevoBanco: BancoFiltroMasivo) => {
    setBanco(nuevoBanco);
    setBaseVersion(null);
    setUltimoResultado(null);
  };

  const handleSeleccionarBaseGuardada = async (lista: ListaGuardadaItem) => {
    setCargandoBaseVersion(true);
    setError(null);
    try {
      const res = await obtenerPersonasVersion(lista.id);
      setBaseVersion({
        lista,
        id_personas: res.id_personas,
        activas: res.activas,
        inactivas: res.inactivas,
        personas: res.personas,
      });
      setMostrarGuardadas(false);
      setUltimoResultado(null);
      setPaginaTabla(1);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'No se pudieron obtener las personas de la lista seleccionada.'
      );
    } finally {
      setCargandoBaseVersion(false);
    }
  };

  const baseIds = useMemo(() => {
    if (baseVersion) return new Set(baseVersion.id_personas);
    return new Set((listaActual?.personas ?? []).map((p) => p.id_persona));
  }, [baseVersion, listaActual]);

  const descripcionSugerida = baseVersion
    ? baseVersion.lista.descripcion ?? ''
    : listaActual?.resumen.descripcion ?? '';

  const handleConfirmarSubida = async (idsAgregar: number[], descripcion: string) => {
    setSubiendo(true);
    setError(null);
    setUltimoResultado(null);
    try {
      const res = await agregarRegistrosLista({
        banco_destino: banco,
        origen_base: baseVersion ? 'VERSION' : 'ACTUAL',
        id_version_base: baseVersion ? baseVersion.lista.id : null,
        id_personas_agregar: idsAgregar,
        descripcion: descripcion || null,
      });
      setUltimoResultado(res);
      if (res.ok) {
        setBaseVersion(null);
        await cargarActual(banco);
      } else {
        setError(res.mensaje);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error al subir la lista unificada.');
    } finally {
      setSubiendo(false);
    }
  };

  const handleDescargarActual = async () => {
    setDescargando(true);
    setError(null);
    try {
      await descargarListaActual(banco);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo descargar la lista vigente.');
    } finally {
      setDescargando(false);
    }
  };

  const personasTablaBase = useMemo(
    () => (baseVersion ? baseVersion.personas : listaActual?.personas ?? []),
    [baseVersion, listaActual]
  );

  const personasFiltradas = useMemo(() => {
    const q = busquedaTabla.trim().toLowerCase();
    if (!q) return personasTablaBase;
    return personasTablaBase.filter(
      (p) =>
        String(p.id_persona).includes(q) ||
        (p.numero_doc ?? '').toLowerCase().includes(q) ||
        (p.apellido ?? '').toLowerCase().includes(q) ||
        (p.nombre ?? '').toLowerCase().includes(q)
    );
  }, [personasTablaBase, busquedaTabla]);

  const totalPaginasTabla = Math.max(1, Math.ceil(personasFiltradas.length / FILAS_POR_PAGINA));
  const paginaSegura = Math.min(paginaTabla, totalPaginasTabla);
  const personasPagina = personasFiltradas.slice(
    (paginaSegura - 1) * FILAS_POR_PAGINA,
    paginaSegura * FILAS_POR_PAGINA
  );

  return (
    <div className="space-y-5">
      {/* Cabecera */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="m-0 text-xl font-bold text-slate-900">
              Reportes Complementarios del Monolito
            </h2>
            <p className="m-0 mt-1 text-sm text-slate-500">
              Gestión aditiva de listas de <strong>Presentaciones Filtro Masivo</strong> de CoopYa:
              partí de tu lista vigente o de cualquier lista guardada, agregá personas y subila
              unificada como nueva versión vigente.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="Banco destino"
              value={banco}
              onChange={(e) => handleCambiarBanco(e.target.value as BancoFiltroMasivo)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-semibold text-slate-800"
            >
              {BANCOS_FILTRO_MASIVO.map((b) => (
                <option key={b.value} value={b.value}>
                  Banco destino: {b.label}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={() => setMostrarGuardadas((v) => !v)}
              className="cursor-pointer rounded-lg border border-blue-600 bg-blue-50 px-3.5 py-2 text-sm font-semibold text-blue-700 hover:bg-blue-100"
            >
              {mostrarGuardadas ? 'Ocultar listas guardadas' : 'Ver listas guardadas'}
            </button>

            <button
              type="button"
              disabled={descargando || !listaActual || listaActual.personas.length === 0}
              onClick={() => void handleDescargarActual()}
              className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            >
              {descargando ? 'Descargando...' : 'Descargar mi lista'}
            </button>
          </div>
        </div>

        {/* Banner de lista base elegida */}
        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700">
          {baseVersion ? (
            <>
              <span>
                <strong>Base seleccionada (lista guardada):</strong> Versión #{baseVersion.lista.id}{' '}
                de <strong>{baseVersion.lista.usuario}</strong> ({baseVersion.lista.banco}) ·{' '}
                <strong>{baseVersion.id_personas.length.toLocaleString('es-AR')}</strong> personas.
                Al subir, se guardará como <strong>tu lista vigente en {banco}</strong>.
              </span>
              <button
                type="button"
                onClick={() => setBaseVersion(null)}
                className="cursor-pointer rounded border border-slate-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-100"
              >
                Volver a mi lista vigente de {banco}
              </button>
            </>
          ) : (
            <span>
              <strong>Base seleccionada:</strong> Tu lista vigente en <strong>{banco}</strong> (
              {cargandoActual
                ? 'cargando...'
                : `${(listaActual?.resumen.total ?? 0).toLocaleString('es-AR')} personas`}
              {listaActual?.resumen.id_version ? ` · Versión #${listaActual.resumen.id_version}` : ''}
              {listaActual?.resumen.descripcion ? ` · “${listaActual.resumen.descripcion}”` : ''})
            </span>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          {error}
        </div>
      )}

      {ultimoResultado && (
        <div
          className={`rounded-xl border px-4 py-3 text-sm ${
            ultimoResultado.ok
              ? 'border-emerald-200 bg-emerald-50 text-emerald-900'
              : 'border-amber-200 bg-amber-50 text-amber-900'
          }`}
        >
          <div className="font-bold">{ultimoResultado.mensaje}</div>
          <div className="mt-1 flex flex-wrap gap-4 text-xs">
            <span>Base: {ultimoResultado.total_base.toLocaleString('es-AR')}</span>
            <span>Nuevos agregados: {ultimoResultado.nuevos_agregados.toLocaleString('es-AR')}</span>
            <span>
              Ya estaban en base: {ultimoResultado.ya_existentes_en_base.toLocaleString('es-AR')}
            </span>
            <span>
              Total subido: <strong>{ultimoResultado.total_final_subido.toLocaleString('es-AR')}</strong>
            </span>
            {ultimoResultado.id_version_nueva && (
              <span>Nueva versión: #{ultimoResultado.id_version_nueva}</span>
            )}
            {ultimoResultado.activos !== null && (
              <span>
                Activos: {ultimoResultado.activos} · Inactivos: {ultimoResultado.inactivos ?? 0}
              </span>
            )}
          </div>
          {ultimoResultado.id_personas_invalidos.length > 0 && (
            <div className="mt-1.5 text-xs font-semibold text-red-700">
              IdPersona inexistentes en CoopYa:{' '}
              {ultimoResultado.id_personas_invalidos.slice(0, 20).join(', ')}
            </div>
          )}
        </div>
      )}

      {mostrarGuardadas && (
        <ListasGuardadasPanel
          idVersionSeleccionada={baseVersion?.lista.id ?? null}
          cargandoBase={cargandoBaseVersion}
          onSeleccionarBase={(l) => void handleSeleccionarBaseGuardada(l)}
          onCerrar={() => setMostrarGuardadas(false)}
        />
      )}

      {/* Tarjetas de resumen de la lista base activa (vigente o guardada seleccionada) */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div
          className={`rounded-xl border p-4 shadow-sm ${
            baseVersion ? 'border-blue-300 bg-blue-50/40' : 'border-slate-200 bg-white'
          }`}
        >
          <div className="text-xs font-medium text-slate-500">
            {baseVersion
              ? `Lista base (#${baseVersion.lista.id} · ${baseVersion.lista.usuario})`
              : `Mi lista vigente (${banco})`}
          </div>
          <div className="mt-1 text-2xl font-bold text-slate-900">
            {cargandoActual || cargandoBaseVersion
              ? '...'
              : (baseVersion
                  ? baseVersion.id_personas.length
                  : listaActual?.resumen.total ?? 0
                ).toLocaleString('es-AR')}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs font-medium text-slate-500">Personas activas</div>
          <div className="mt-1 text-2xl font-bold text-emerald-700">
            {cargandoActual || cargandoBaseVersion
              ? '...'
              : (baseVersion
                  ? baseVersion.activas
                  : listaActual?.resumen.activas ?? 0
                ).toLocaleString('es-AR')}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs font-medium text-slate-500">Inactivas</div>
          <div className="mt-1 text-2xl font-bold text-amber-700">
            {cargandoActual || cargandoBaseVersion
              ? '...'
              : (baseVersion
                  ? baseVersion.inactivas
                  : listaActual?.resumen.inactivas ?? 0
                ).toLocaleString('es-AR')}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="text-xs font-medium text-slate-500">
            {baseVersion ? 'Fecha de la versión base' : 'Última carga'}
          </div>
          <div className="mt-1 text-sm font-semibold text-slate-800">
            {cargandoActual || cargandoBaseVersion
              ? '...'
              : formatearFechaHora(
                  baseVersion ? baseVersion.lista.fecha : listaActual?.resumen.fecha_carga ?? null
                )}
          </div>
        </div>
      </div>

      {/* Panel de agregado (Excel + Carga manual) */}
      <AgregarRegistrosPanel
        bancoDestino={banco}
        baseIds={baseIds}
        descripcionSugerida={descripcionSugerida}
        subiendo={subiendo}
        onConfirmarSubida={handleConfirmarSubida}
      />

      {/* Tabla de personas en la lista base seleccionada */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
          <h3 className="m-0 text-base font-bold text-slate-900">
            {baseVersion
              ? `Personas en la lista base #${baseVersion.lista.id} (${baseVersion.lista.usuario} · ${baseVersion.lista.banco}) (${personasFiltradas.length.toLocaleString('es-AR')})`
              : `Personas en tu lista vigente de ${banco} (${personasFiltradas.length.toLocaleString('es-AR')})`}
          </h3>
          <input
            type="text"
            value={busquedaTabla}
            onChange={(e) => {
              setBusquedaTabla(e.target.value);
              setPaginaTabla(1);
            }}
            placeholder="Filtrar por IdPersona, DNI o nombre..."
            className="w-64 rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-800"
          />
        </div>

        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500">
                <th className="px-3 py-2">IdPersona</th>
                <th className="px-3 py-2">Persona</th>
                <th className="px-3 py-2">DNI</th>
                <th className="px-3 py-2">Estado</th>
                <th className="px-3 py-2">Fecha de carga</th>
              </tr>
            </thead>
            <tbody>
              {cargandoActual ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-slate-400">
                    Cargando lista vigente de {banco}...
                  </td>
                </tr>
              ) : personasPagina.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-3 py-6 text-center text-slate-400">
                    Tu lista vigente de {banco} no tiene personas cargadas (o no hay coincidencias).
                  </td>
                </tr>
              ) : (
                personasPagina.map((p) => (
                  <tr key={p.id_persona} className="border-b border-slate-100 hover:bg-slate-50">
                    <td className="px-3 py-2 font-mono text-xs font-semibold text-slate-800">
                      {p.id_persona}
                    </td>
                    <td className="px-3 py-2 text-slate-900">
                      {[p.apellido, p.nombre].filter(Boolean).join(', ') || '-'}
                    </td>
                    <td className="px-3 py-2 font-mono text-xs text-slate-700">
                      {p.numero_doc || '-'}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`inline-block rounded-full px-2 py-0.5 text-xs font-semibold ${
                          p.estado === 'ACTIVA'
                            ? 'bg-emerald-100 text-emerald-800'
                            : 'bg-amber-100 text-amber-800'
                        }`}
                      >
                        {p.estado}
                      </span>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-500">
                      {formatearFechaHora(p.fecha)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        {totalPaginasTabla > 1 && (
          <div className="mt-3 flex items-center justify-between text-xs text-slate-600">
            <span>
              Página {paginaSegura} de {totalPaginasTabla}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={paginaSegura <= 1}
                onClick={() => setPaginaTabla((p) => Math.max(1, p - 1))}
                className="cursor-pointer rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
              >
                Anterior
              </button>
              <button
                type="button"
                disabled={paginaSegura >= totalPaginasTabla}
                onClick={() => setPaginaTabla((p) => Math.min(totalPaginasTabla, p + 1))}
                className="cursor-pointer rounded border border-slate-300 px-2.5 py-1 hover:bg-slate-50 disabled:opacity-40"
              >
                Siguiente
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
