import { useEffect, useMemo, useState } from 'react';
import {
  buscarPersonasPorFechaAlta,
  descargarExcelAltasFaltantes,
  listarTiposOrganismo,
} from './filtrosMasivosApi';
import type {
  BuscarPorFechaAltaResponse,
  CampoFechaOracle,
  FuenteBusquedaAltas,
  TipoOrganismoItem,
} from './filtrosMasivosApi';

interface Props {
  baseIds: Set<number>;
  deshabilitado: boolean;
  onSumarPersonas: (items: { id_persona: number; etiqueta?: string }[]) => void;
}

export function AgregarPorFechaAltaCard({
  baseIds,
  deshabilitado,
  onSumarPersonas,
}: Props) {
  const [fechaDesde, setFechaDesde] = useState('');
  const [fechaHasta, setFechaHasta] = useState('');
  const [fuente, setFuente] = useState<FuenteBusquedaAltas>('ORACLE_PRESTAMO');
  const [campoFechaOracle, setCampoFechaOracle] = useState<CampoFechaOracle>('VENCIMIENTO_CUOTA');
  const [numeroCuota, setNumeroCuota] = useState('1');
  const [soloCuotasActivas, setSoloCuotasActivas] = useState(true);
  const [tipos, setTipos] = useState<TipoOrganismoItem[]>([]);
  const [tiposSeleccionados, setTiposSeleccionados] = useState<Set<number>>(new Set());
  const [busquedaTipo, setBusquedaTipo] = useState('');
  const [mostrarTipos, setMostrarTipos] = useState(false);

  const [buscando, setBuscando] = useState(false);
  const [descargandoFaltantes, setDescargandoFaltantes] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultado, setResultado] = useState<BuscarPorFechaAltaResponse | null>(null);
  const [verMuestra, setVerMuestra] = useState(false);
  const [verNoSincronizadas, setVerNoSincronizadas] = useState(false);

  useEffect(() => {
    void listarTiposOrganismo()
      .then(setTipos)
      .catch(() => {});
  }, []);

  const tiposFiltrados = useMemo(() => {
    const q = busquedaTipo.trim().toLowerCase();
    if (!q) return tipos;
    return tipos.filter(
      (t) => t.nombre.toLowerCase().includes(q) || String(t.id).includes(q)
    );
  }, [tipos, busquedaTipo]);

  const toggleTipo = (id: number) => {
    setTiposSeleccionados((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleBuscar = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!fechaDesde || !fechaHasta) {
      setError('Completá ambas fechas (desde y hasta) para buscar altas.');
      return;
    }
    if (fechaDesde > fechaHasta) {
      setError('La fecha de alta desde no puede ser posterior a la fecha hasta.');
      return;
    }
    const cuotaParsed = numeroCuota.trim() ? Number(numeroCuota.trim()) : null;
    if (
      fuente === 'ORACLE_PRESTAMO' &&
      campoFechaOracle === 'VENCIMIENTO_CUOTA' &&
      cuotaParsed !== null &&
      (!Number.isInteger(cuotaParsed) || cuotaParsed < 1 || cuotaParsed > 360)
    ) {
      setError('El Nº de cuota debe ser un entero entre 1 y 360 (o vacío para todas).');
      return;
    }

    setBuscando(true);
    try {
      const res = await buscarPersonasPorFechaAlta({
        fecha_desde: fechaDesde,
        fecha_hasta: fechaHasta,
        tipo_ids: Array.from(tiposSeleccionados),
        fuente,
        campo_fecha_oracle: campoFechaOracle,
        numero_cuota:
          fuente === 'ORACLE_PRESTAMO' && campoFechaOracle === 'VENCIMIENTO_CUOTA'
            ? cuotaParsed
            : null,
        solo_cuotas_activas: soloCuotasActivas,
      });
      setResultado(res);
      setVerMuestra(false);
      setVerNoSincronizadas(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudieron consultar las altas.');
      setResultado(null);
    } finally {
      setBuscando(false);
    }
  };

  const handleDescargarFaltantes = async () => {
    if (!resultado || resultado.id_personas_no_sincronizadas.length === 0) return;
    setDescargandoFaltantes(true);
    setError(null);
    try {
      await descargarExcelAltasFaltantes(resultado.id_personas_no_sincronizadas);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : 'No se pudo generar el Excel de altas faltantes.'
      );
    } finally {
      setDescargandoFaltantes(false);
    }
  };

  const conteoNuevos = useMemo(() => {
    if (!resultado) return { nuevos: 0, yaEnBase: 0 };
    let nuevos = 0;
    let yaEnBase = 0;
    for (const pid of resultado.id_personas) {
      if (baseIds.has(pid)) yaEnBase += 1;
      else nuevos += 1;
    }
    return { nuevos, yaEnBase };
  }, [resultado, baseIds]);

  const handleSumarABandeja = () => {
    if (!resultado || resultado.id_personas.length === 0) return;
    const etiquetas = new Map<number, string>();
    for (const m of resultado.muestra) {
      const nombre = [m.apellido, m.nombre].filter(Boolean).join(', ');
      if (nombre) etiquetas.set(m.id_persona, nombre);
    }
    onSumarPersonas(
      resultado.id_personas.map((id) => ({
        id_persona: id,
        etiqueta: etiquetas.get(id),
      }))
    );
  };

  return (
    <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50/70 p-4">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <div className="text-sm font-semibold text-slate-800">
          3. Agregar por fecha / vencimiento
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label htmlFor="alta-fuente" className="font-medium text-slate-600">
            Origen:
          </label>
          <select
            id="alta-fuente"
            value={fuente}
            onChange={(e) => setFuente(e.target.value as FuenteBusquedaAltas)}
            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
          >
            <option value="ORACLE_PRESTAMO">Oracle Préstamos / Cuotas</option>
            <option value="COOPYA_PERSONA">CoopYa Personas (solo FechaAlta)</option>
          </select>

          {fuente === 'ORACLE_PRESTAMO' && (
            <>
              <label htmlFor="oracle-campo-fecha" className="font-medium text-slate-600">
                Fecha:
              </label>
              <select
                id="oracle-campo-fecha"
                value={campoFechaOracle}
                onChange={(e) => setCampoFechaOracle(e.target.value as CampoFechaOracle)}
                className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800"
              >
                <option value="VENCIMIENTO_CUOTA">Vencimiento cuota (Caída)</option>
                <option value="FECHA_ALTA">Alta del préstamo</option>
              </select>
            </>
          )}
        </div>
      </div>
      <p className="m-0 mb-3 text-xs text-slate-500">
        {fuente === 'ORACLE_PRESTAMO'
          ? campoFechaOracle === 'VENCIMIENTO_CUOTA'
            ? 'Busca en Oracle por fecha de vencimiento de cuota (igual que Caída de Cuotas) con filtro por Nº de cuota y cruza contra CoopYa para detectar personas faltantes.'
            : 'Busca préstamos dados de alta en Oracle entre ambas fechas (incluye renovaciones) y valida su existencia en CoopYa.'
          : 'Busca personas en CoopYa (activas y no activas) dadas de alta entre ambas fechas, con filtro opcional por Tipo de Organismo.'}
      </p>

      <form onSubmit={(e) => void handleBuscar(e)} className="grid grid-cols-1 gap-3 sm:grid-cols-4">
        <div>
          <label htmlFor="alta-desde" className="mb-1 block text-xs font-medium text-slate-600">
            {fuente === 'ORACLE_PRESTAMO' && campoFechaOracle === 'VENCIMIENTO_CUOTA'
              ? 'Vencimiento desde *'
              : 'Fecha alta desde *'}
          </label>
          <input
            id="alta-desde"
            type="date"
            required
            value={fechaDesde}
            onChange={(e) => setFechaDesde(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-800"
          />
        </div>

        <div>
          <label htmlFor="alta-hasta" className="mb-1 block text-xs font-medium text-slate-600">
            {fuente === 'ORACLE_PRESTAMO' && campoFechaOracle === 'VENCIMIENTO_CUOTA'
              ? 'Vencimiento hasta *'
              : 'Fecha alta hasta *'}
          </label>
          <input
            id="alta-hasta"
            type="date"
            required
            value={fechaHasta}
            onChange={(e) => setFechaHasta(e.target.value)}
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-800"
          />
        </div>

        <div>
          <span className="mb-1 block text-xs font-medium text-slate-600">
            Tipo de organismo (opcional)
          </span>
          <button
            type="button"
            onClick={() => setMostrarTipos((v) => !v)}
            className="flex w-full cursor-pointer items-center justify-between rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-left text-xs text-slate-800 hover:bg-slate-50"
          >
            <span className="truncate">
              {tiposSeleccionados.size === 0
                ? 'Todos los organismos'
                : `${tiposSeleccionados.size} seleccionado(s)`}
            </span>
            <span className="ml-1 text-slate-400">{mostrarTipos ? '▴' : '▾'}</span>
          </button>
        </div>

        <div className="flex items-end">
          <button
            type="submit"
            disabled={buscando || deshabilitado || !fechaDesde || !fechaHasta}
            className="w-full cursor-pointer rounded-lg bg-slate-800 px-4 py-1.5 text-xs font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
          >
            {buscando ? 'Buscando...' : 'Buscar'}
          </button>
        </div>

        {fuente === 'ORACLE_PRESTAMO' && (
          <div className="sm:col-span-4 flex flex-wrap items-center gap-4 pt-1">
            {campoFechaOracle === 'VENCIMIENTO_CUOTA' && (
              <div className="flex items-center gap-2 text-xs">
                <label htmlFor="oracle-nro-cuota" className="font-medium text-slate-600">
                  Nº de cuota:
                </label>
                <input
                  id="oracle-nro-cuota"
                  type="number"
                  min={1}
                  max={360}
                  value={numeroCuota}
                  onChange={(e) => setNumeroCuota(e.target.value)}
                  placeholder="Todas"
                  className="w-24 rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs text-slate-800"
                />
                <span className="text-[11px] text-slate-500">(vacío = todas)</span>
              </div>
            )}
            <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={soloCuotasActivas}
                onChange={(e) => setSoloCuotasActivas(e.target.checked)}
              />
              <span>Solo cuotas y préstamos activos (Pre-Liq / Liq)</span>
            </label>
          </div>
        )}
      </form>

      {mostrarTipos && (
        <div className="mt-3 rounded-lg border border-slate-200 bg-white p-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <input
              type="text"
              value={busquedaTipo}
              onChange={(e) => setBusquedaTipo(e.target.value)}
              placeholder="Filtrar tipo de organismo..."
              className="flex-1 rounded-md border border-slate-300 px-2.5 py-1 text-xs text-slate-800"
            />
            {tiposSeleccionados.size > 0 && (
              <button
                type="button"
                onClick={() => setTiposSeleccionados(new Set())}
                className="cursor-pointer text-xs font-medium text-blue-700 underline"
              >
                Limpiar ({tiposSeleccionados.size})
              </button>
            )}
          </div>
          <div className="grid max-h-44 grid-cols-1 gap-1 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">
            {tiposFiltrados.map((t) => (
              <label
                key={t.id}
                className="flex cursor-pointer items-center gap-2 rounded px-1.5 py-1 text-xs text-slate-700 hover:bg-slate-50"
              >
                <input
                  type="checkbox"
                  checked={tiposSeleccionados.has(t.id)}
                  onChange={() => toggleTipo(t.id)}
                />
                <span className="truncate">
                  {t.nombre}
                  {!t.activo && <span className="ml-1 text-slate-400">(inactivo)</span>}
                </span>
              </label>
            ))}
          </div>
        </div>
      )}

      {error && (
        <div className="mt-2.5 rounded-md border border-red-200 bg-red-50 px-3 py-1.5 text-xs text-red-700">
          {error}
        </div>
      )}

      {resultado && (
        <div className="mt-3 rounded-lg border border-emerald-200 bg-white p-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-700">
              <span>
                Encontradas: <strong>{resultado.total.toLocaleString('es-AR')}</strong>
              </span>
              <span className="text-emerald-700">
                Activas: <strong>{resultado.activas.toLocaleString('es-AR')}</strong>
              </span>
              <span className="text-amber-700">
                No activas: <strong>{resultado.inactivas.toLocaleString('es-AR')}</strong>
              </span>
              <span>
                Nuevas reales:{' '}
                <strong className="text-blue-700">
                  {conteoNuevos.nuevos.toLocaleString('es-AR')}
                </strong>
                {conteoNuevos.yaEnBase > 0 && (
                  <span className="text-slate-500">
                    {' '}
                    ({conteoNuevos.yaEnBase.toLocaleString('es-AR')} ya en base)
                  </span>
                )}
              </span>
            </div>

            <div className="flex items-center gap-2">
              {resultado.muestra.length > 0 && (
                <button
                  type="button"
                  onClick={() => setVerMuestra((v) => !v)}
                  className="cursor-pointer rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
                >
                  {verMuestra ? 'Ocultar vista previa' : 'Ver vista previa'}
                </button>
              )}
              <button
                type="button"
                disabled={resultado.total === 0 || deshabilitado}
                onClick={handleSumarABandeja}
                className="cursor-pointer rounded-md bg-blue-600 px-3 py-1 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-40"
              >
                + Sumar {resultado.total.toLocaleString('es-AR')} a la bandeja
              </button>
            </div>
          </div>

          {verMuestra && resultado.muestra.length > 0 && (
            <div className="mt-2.5 max-h-48 overflow-y-auto rounded border border-slate-200">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-[11px] uppercase text-slate-500">
                    <th className="px-2.5 py-1.5">IdPersona</th>
                    <th className="px-2.5 py-1.5">Persona</th>
                    <th className="px-2.5 py-1.5">DNI</th>
                    <th className="px-2.5 py-1.5">Estado</th>
                    <th className="px-2.5 py-1.5">Alta</th>
                    <th className="px-2.5 py-1.5">Organismo</th>
                  </tr>
                </thead>
                <tbody>
                  {resultado.muestra.map((m) => (
                    <tr key={m.id_persona} className="border-b border-slate-100">
                      <td className="px-2.5 py-1 font-mono font-semibold text-slate-700">
                        {m.id_persona}
                      </td>
                      <td className="px-2.5 py-1 text-slate-900">
                        {[m.apellido, m.nombre].filter(Boolean).join(', ') || '-'}
                      </td>
                      <td className="px-2.5 py-1 font-mono text-slate-600">
                        {m.numero_doc || '-'}
                      </td>
                      <td className="px-2.5 py-1">
                        <span
                          className={`inline-block rounded-full px-1.5 py-0.5 text-[10px] font-semibold ${
                            m.estado === 'ACTIVA'
                              ? 'bg-emerald-100 text-emerald-800'
                              : 'bg-amber-100 text-amber-800'
                          }`}
                        >
                          {m.estado}
                        </span>
                      </td>
                      <td className="px-2.5 py-1 text-slate-600">{m.fecha_alta || '-'}</td>
                      <td className="px-2.5 py-1 text-slate-600">{m.tipo_nombre || '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {resultado.total > resultado.muestra.length && (
                <div className="bg-slate-50 px-2.5 py-1 text-[11px] text-slate-500">
                  Mostrando primeros {resultado.muestra.length} de{' '}
                  {resultado.total.toLocaleString('es-AR')} registros. Al sumar a la bandeja se
                  incluyen todos.
                </div>
              )}
            </div>
          )}

          {resultado.no_sincronizadas > 0 && (
            <div className="mt-3 rounded-lg border border-amber-300 bg-amber-50 p-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="text-xs text-amber-900">
                  <strong>
                    {resultado.no_sincronizadas.toLocaleString('es-AR')} persona(s)
                  </strong>{' '}
                  tienen préstamo en Oracle en este rango pero{' '}
                  <strong>aún no existen en CoopYa</strong> (no se pueden sumar al Masivo hasta
                  importarlas).
                </div>
                <div className="flex items-center gap-2">
                  {resultado.muestra_no_sincronizadas.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setVerNoSincronizadas((v) => !v)}
                      className="cursor-pointer rounded-md border border-amber-300 bg-white px-2.5 py-1 text-xs font-medium text-amber-900 hover:bg-amber-100"
                    >
                      {verNoSincronizadas ? 'Ocultar faltantes' : 'Ver faltantes'}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={descargandoFaltantes}
                    onClick={() => void handleDescargarFaltantes()}
                    className="cursor-pointer rounded-md bg-amber-600 px-3 py-1 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                  >
                    {descargandoFaltantes
                      ? 'Generando Excel...'
                      : 'Descargar Excel de altas faltantes (.xlsx)'}
                  </button>
                </div>
              </div>

              {verNoSincronizadas && resultado.muestra_no_sincronizadas.length > 0 && (
                <div className="mt-2.5 max-h-44 overflow-y-auto rounded border border-amber-200 bg-white">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-amber-200 bg-amber-50/70 text-[11px] uppercase text-amber-900">
                        <th className="px-2.5 py-1.5">IdPersona</th>
                        <th className="px-2.5 py-1.5">Persona</th>
                        <th className="px-2.5 py-1.5">DNI</th>
                        <th className="px-2.5 py-1.5">Fecha préstamo</th>
                        <th className="px-2.5 py-1.5">Organismo</th>
                      </tr>
                    </thead>
                    <tbody>
                      {resultado.muestra_no_sincronizadas.map((m) => (
                        <tr key={m.id_persona} className="border-b border-amber-100">
                          <td className="px-2.5 py-1 font-mono font-semibold text-slate-700">
                            {m.id_persona}
                          </td>
                          <td className="px-2.5 py-1 text-slate-900">
                            {[m.apellido, m.nombre].filter(Boolean).join(', ') || '-'}
                          </td>
                          <td className="px-2.5 py-1 font-mono text-slate-600">
                            {m.numero_doc || '-'}
                          </td>
                          <td className="px-2.5 py-1 text-slate-600">{m.fecha_alta || '-'}</td>
                          <td className="px-2.5 py-1 text-slate-600">{m.tipo_nombre || '-'}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
