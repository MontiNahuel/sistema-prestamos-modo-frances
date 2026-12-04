import { useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import {
  COLUMNAS_AMSESA_EXPORT,
  construirTablaExcelAmsesaNoEncontrados,
  construirTablaExcelAmsesaPersonas,
} from './amsesaPersonas';
import type {
  AmsesaBuscarPersonasResponse,
  AmsesaPersonaItem,
  ColumnaAmsesaKey,
  ModoBusquedaAmsesa,
  ParsearExcelAmsesaResponse,
} from './amsesaPersonas';
import { buscarPersonasAmsesa, parsearExcelAmsesa } from './reportesExtraApi';

type PestanaAmsesa = 'normales' | 'repetidos' | 'no_encontrados';

const POR_PAGINA = 50;

interface AmsesaPersonasViewProps {
  selectorReporte?: ReactNode;
}

export function AmsesaPersonasView({ selectorReporte }: AmsesaPersonasViewProps) {
  const inputFileRef = useRef<HTMLInputElement | null>(null);
  const [modo, setModo] = useState<ModoBusquedaAmsesa>('documento_nro');
  const [archivoInfo, setArchivoInfo] = useState<ParsearExcelAmsesaResponse | null>(null);
  const [respuesta, setRespuesta] = useState<AmsesaBuscarPersonasResponse | null>(null);
  const [pestana, setPestana] = useState<PestanaAmsesa>('normales');
  const [busqueda, setBusqueda] = useState('');
  const [pagina, setPagina] = useState(1);

  const [columnasExport, setColumnasExport] = useState<ColumnaAmsesaKey[]>(() =>
    COLUMNAS_AMSESA_EXPORT.filter((c) => c.porDefecto).map((c) => c.key)
  );

  const [leyendo, setLeyendo] = useState(false);
  const [buscando, setBuscando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const cambiarModo = (nuevoModo: ModoBusquedaAmsesa) => {
    setModo(nuevoModo);
    setArchivoInfo(null);
    setRespuesta(null);
    setError(null);
    setPagina(1);
    if (inputFileRef.current) inputFileRef.current.value = '';
  };

  const manejarArchivo = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;

    setLeyendo(true);
    setError(null);
    setArchivoInfo(null);
    setRespuesta(null);
    setPagina(1);

    try {
      const parsed = await parsearExcelAmsesa(file, modo);
      setArchivoInfo(parsed);
    } catch (err) {
      setError(err instanceof Error ? err.message : `No se pudo leer "${file.name}".`);
    } finally {
      setLeyendo(false);
      if (inputFileRef.current) inputFileRef.current.value = '';
    }
  };

  const ejecutarBusqueda = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!archivoInfo || archivoInfo.valores_unicos.length === 0) return;

    setBuscando(true);
    setError(null);
    setPagina(1);
    try {
      const res = await buscarPersonasAmsesa({
        modo,
        valores: archivoInfo.valores_unicos,
      });
      setRespuesta(res);
      if (res.normales.length > 0) setPestana('normales');
      else if (res.repetidos.length > 0) setPestana('repetidos');
      else setPestana('no_encontrados');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Error al consultar Oracle prestaprod.persona.');
    } finally {
      setBuscando(false);
    }
  };

  const toggleColumna = (key: ColumnaAmsesaKey) => {
    setColumnasExport((prev) => {
      if (prev.includes(key)) {
        if (prev.length === 1) return prev;
        return prev.filter((k) => k !== key);
      }
      return [...prev, key];
    });
  };

  const filasPersonasActivas = useMemo<AmsesaPersonaItem[]>(() => {
    if (!respuesta || pestana === 'no_encontrados') return [];
    const base = pestana === 'normales' ? respuesta.normales : respuesta.repetidos;
    const q = busqueda.trim().toLowerCase();
    if (!q) return base;
    return base.filter(
      (p) =>
        String(p.id_persona).includes(q) ||
        (p.documento_nro ?? '').toLowerCase().includes(q) ||
        String(p.idsocio ?? '').includes(q) ||
        (p.apellido ?? '').toLowerCase().includes(q) ||
        (p.nombre ?? '').toLowerCase().includes(q) ||
        p.valor_buscado.toLowerCase().includes(q)
    );
  }, [respuesta, pestana, busqueda]);

  const filasNoEncontradasActivas = useMemo(() => {
    if (!respuesta || pestana !== 'no_encontrados') return [];
    const q = busqueda.trim().toLowerCase();
    if (!q) return respuesta.no_encontrados;
    return respuesta.no_encontrados.filter(
      (n) =>
        n.valor_buscado.toLowerCase().includes(q) || n.motivo.toLowerCase().includes(q)
    );
  }, [respuesta, pestana, busqueda]);

  const totalFilasTab =
    pestana === 'no_encontrados'
      ? filasNoEncontradasActivas.length
      : filasPersonasActivas.length;
  const totalPaginas = Math.max(1, Math.ceil(totalFilasTab / POR_PAGINA));
  const paginaActual = Math.min(pagina, totalPaginas);

  const personasVisibles = filasPersonasActivas.slice(
    (paginaActual - 1) * POR_PAGINA,
    paginaActual * POR_PAGINA
  );
  const noEncontradosVisibles = filasNoEncontradasActivas.slice(
    (paginaActual - 1) * POR_PAGINA,
    paginaActual * POR_PAGINA
  );

  const columnasDisponibles = useMemo(
    () =>
      COLUMNAS_AMSESA_EXPORT.filter((c) => !c.soloIdSocio || modo === 'idsocio'),
    [modo]
  );

  const exportarExcel = async () => {
    if (!respuesta) return;
    setExportando(true);
    setError(null);
    try {
      const ExcelJS = (await import('exceljs')).default;
      const libro = new ExcelJS.Workbook();
      const colsActivas = columnasExport.filter(
        (k) => modo === 'idsocio' || k !== 'idsocio'
      );

      if (pestana === 'no_encontrados') {
        agregarTablaExcel(
          libro,
          'No encontrados',
          construirTablaExcelAmsesaNoEncontrados(filasNoEncontradasActivas, respuesta.modo)
        );
      } else {
        const nombreHoja = pestana === 'normales' ? 'Normales' : 'Repetidos';
        agregarTablaExcel(
          libro,
          nombreHoja,
          construirTablaExcelAmsesaPersonas(filasPersonasActivas, colsActivas)
        );
      }

      const tag = pestana === 'normales' ? 'normales' : pestana === 'repetidos' ? 'repetidos' : 'no_encontrados';
      await descargarLibroExcel(libro, `amsesa_personas_${respuesta.modo}_${tag}.xlsx`);
    } catch (err) {
      setError(
        err instanceof Error
          ? `No se pudo generar el Excel: ${err.message}`
          : 'No se pudo generar el archivo Excel.'
      );
    } finally {
      setExportando(false);
    }
  };

  const columnaRequerida = modo === 'documento_nro' ? 'documento_nro' : 'idsocio';

  return (
    <>
      <form className="reportes-filtros" onSubmit={(e) => void ejecutarBusqueda(e)}>
        {selectorReporte}

        <label>
          Buscar por
          <select
            value={modo}
            onChange={(e) => cambiarModo(e.target.value as ModoBusquedaAmsesa)}
          >
            <option value="documento_nro">Número de documento (documento_nro)</option>
            <option value="idsocio">Nro. de Socio (idsocio)</option>
          </select>
        </label>

        <label>
          Archivo Excel (.xlsx / .csv) — columna <code>{columnaRequerida}</code>
          <input
            ref={inputFileRef}
            type="file"
            accept=".xlsx,.csv"
            disabled={leyendo || buscando}
            onChange={(e) => void manejarArchivo(e)}
            className="text-xs file:mr-2.5 file:cursor-pointer file:rounded file:border-0 file:bg-blue-50 file:px-2.5 file:py-1 file:text-xs file:font-semibold file:text-blue-700 hover:file:bg-blue-100"
          />
        </label>

        <div className="flex items-end gap-2">
          <button
            type="submit"
            className="reportes-primario flex-1"
            disabled={!archivoInfo || leyendo || buscando}
          >
            {leyendo ? 'Leyendo Excel...' : buscando ? 'Buscando en Oracle...' : 'Buscar Personas'}
          </button>
          <button
            type="button"
            className="reportes-excel"
            disabled={!respuesta || totalFilasTab === 0 || exportando}
            onClick={() => void exportarExcel()}
          >
            {exportando ? 'Exportando...' : 'Excel'}
          </button>
        </div>
      </form>

      {archivoInfo && (
        <div className="mb-3 rounded-lg border border-blue-200 bg-blue-50 px-4 py-2.5 text-xs text-blue-900">
          Archivo <strong>{archivoInfo.archivo}</strong> leído · Columna{' '}
          <code>{archivoInfo.columna_requerida}</code> ·{' '}
          <strong>{archivoInfo.valores_unicos.length.toLocaleString('es-AR')}</strong> valores
          únicos a buscar
          {archivoInfo.duplicados_en_archivo > 0 &&
            ` · ${archivoInfo.duplicados_en_archivo} repetidos dentro del Excel`}
          {archivoInfo.filas_invalidas.length > 0 &&
            ` · ${archivoInfo.filas_invalidas.length} filas inválidas omitidas`}
        </div>
      )}

      {error && <div className="reportes-error">{error}</div>}

      {buscando && !respuesta && (
        <div className="reportes-resultado p-5" aria-busy="true">
          <div className="mb-3 h-4 w-56 animate-pulse rounded bg-slate-200" />
          <div className="space-y-2">
            <div className="h-9 w-full animate-pulse rounded bg-slate-100" />
            <div className="h-9 w-full animate-pulse rounded bg-slate-100" />
            <div className="h-9 w-full animate-pulse rounded bg-slate-100" />
          </div>
        </div>
      )}

      {!respuesta && !buscando && !error && (
        <div className="reportes-vacio">
          Elegí el criterio (por defecto <strong>documento_nro</strong>), cargá el Excel con la
          columna <code>{columnaRequerida}</code> y presioná <strong>Buscar Personas</strong> para
          obtener el <code>IdPersona</code> desde <code>prestaprod.persona</code>.
        </div>
      )}

      {respuesta && (
        <>
          <div className="reportes-resumen">
            <div>
              <span>Valores buscados</span>
              <strong>{respuesta.resumen.total_buscados.toLocaleString('es-AR')}</strong>
              <span className="text-xs text-slate-500">Modo: {respuesta.modo}</span>
            </div>
            <div>
              <span>Normales (1 coincidencia)</span>
              <strong className="!text-emerald-700">
                {respuesta.resumen.normales_filas.toLocaleString('es-AR')}
              </strong>
              <span className="text-xs text-slate-500">Listos para exportar IdPersona</span>
            </div>
            <div>
              <span>Repetidos (&gt;1 coincidencia)</span>
              <strong className="!text-amber-700">
                {respuesta.resumen.repetidos_filas.toLocaleString('es-AR')}
              </strong>
              <span className="text-xs text-slate-500">
                {respuesta.resumen.repetidos_claves} clave(s) con múltiples IdPersona
              </span>
            </div>
            <div>
              <span>No encontrados</span>
              <strong className="!text-red-700">
                {respuesta.resumen.no_encontrados.toLocaleString('es-AR')}
              </strong>
              <span className="text-xs text-slate-500">Sin registro en Oracle</span>
            </div>
          </div>

          <div className="reportes-resultado">
            {/* Barra superior: pestañas + buscador */}
            <div className="reportes-barra border-b border-slate-200">
              <div className="flex flex-wrap gap-2" role="tablist" aria-label="Clasificación de resultados">
                <button
                  type="button"
                  role="tab"
                  aria-selected={pestana === 'normales'}
                  onClick={() => {
                    setPestana('normales');
                    setPagina(1);
                  }}
                  className={`cursor-pointer rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors duration-150 ${
                    pestana === 'normales'
                      ? 'bg-emerald-700 text-white'
                      : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  Normales ({respuesta.normales.length.toLocaleString('es-AR')})
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={pestana === 'repetidos'}
                  onClick={() => {
                    setPestana('repetidos');
                    setPagina(1);
                  }}
                  className={`cursor-pointer rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors duration-150 ${
                    pestana === 'repetidos'
                      ? 'bg-amber-700 text-white'
                      : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  Repetidos ({respuesta.repetidos.length.toLocaleString('es-AR')})
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={pestana === 'no_encontrados'}
                  onClick={() => {
                    setPestana('no_encontrados');
                    setPagina(1);
                  }}
                  className={`cursor-pointer rounded-lg px-3.5 py-1.5 text-xs font-semibold transition-colors duration-150 ${
                    pestana === 'no_encontrados'
                      ? 'bg-red-700 text-white'
                      : 'border border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  No encontrados ({respuesta.no_encontrados.length.toLocaleString('es-AR')})
                </button>
              </div>

              <input
                type="search"
                aria-label="Filtrar resultados"
                value={busqueda}
                onChange={(e) => {
                  setBusqueda(e.target.value);
                  setPagina(1);
                }}
                placeholder="Filtrar por IdPersona, DNI o nombre..."
                className="w-64 rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-800"
              />
            </div>

            {/* Selector compacto de columnas Excel integrado */}
            {pestana !== 'no_encontrados' && (
              <div className="border-b border-slate-200 bg-slate-50/70 px-5 py-3">
                <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-slate-700">
                    Columnas a exportar en Excel ({columnasExport.length} seleccionadas)
                  </span>
                  <div className="flex gap-3 text-xs">
                    <button
                      type="button"
                      onClick={() => setColumnasExport(columnasDisponibles.map((c) => c.key))}
                      className="cursor-pointer font-medium text-blue-700 underline hover:text-blue-900"
                    >
                      Todas
                    </button>
                    <button
                      type="button"
                      onClick={() => setColumnasExport(['id_persona'])}
                      className="cursor-pointer font-medium text-slate-600 underline hover:text-slate-900"
                    >
                      Solo IdPersona
                    </button>
                  </div>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-1.5">
                  {columnasDisponibles.map((col) => (
                    <label
                      key={col.key}
                      className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-700"
                    >
                      <input
                        type="checkbox"
                        checked={columnasExport.includes(col.key)}
                        onChange={() => toggleColumna(col.key)}
                        className="h-3.5 w-3.5 accent-blue-600"
                      />
                      <span>{col.label}</span>
                    </label>
                  ))}
                </div>
              </div>
            )}

            {pestana === 'no_encontrados' ? (
              <div className="reportes-tabla">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">{respuesta.modo === 'idsocio' ? 'idsocio' : 'documento_nro'}</th>
                      <th scope="col">Motivo</th>
                    </tr>
                  </thead>
                  <tbody>
                    {noEncontradosVisibles.length === 0 ? (
                      <tr>
                        <td colSpan={2} className="py-8 text-center text-slate-500">
                          {busqueda.trim()
                            ? 'Ningún registro coincide con el filtro.'
                            : 'Todas las claves buscadas tuvieron coincidencia en Oracle.'}
                        </td>
                      </tr>
                    ) : (
                      noEncontradosVisibles.map((item, idx) => (
                        <tr key={`${item.valor_buscado}-${idx}`}>
                          <td className="font-mono font-semibold tabular-nums">{item.valor_buscado}</td>
                          <td>{item.motivo}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="reportes-tabla">
                <table>
                  <thead>
                    <tr>
                      <th scope="col">IdPersona</th>
                      {respuesta.modo === 'idsocio' && <th scope="col">idsocio</th>}
                      <th scope="col">documento_nro</th>
                      <th scope="col">Apellido</th>
                      <th scope="col">Nombre</th>
                      <th scope="col">CUIL</th>
                      <th scope="col">Fecha Alta</th>
                      <th scope="col">Estado</th>
                      <th scope="col">Mail</th>
                    </tr>
                  </thead>
                  <tbody>
                    {personasVisibles.length === 0 ? (
                      <tr>
                        <td
                          colSpan={respuesta.modo === 'idsocio' ? 9 : 8}
                          className="py-8 text-center text-slate-500"
                        >
                          {busqueda.trim()
                            ? 'Ningún registro coincide con el filtro.'
                            : pestana === 'repetidos'
                            ? 'Sin claves repetidas: todas las coincidencias tuvieron un único IdPersona.'
                            : 'No se encontraron registros únicos para mostrar en esta pestaña.'}
                        </td>
                      </tr>
                    ) : (
                      personasVisibles.map((p) => (
                        <tr key={`${p.valor_buscado}-${p.id_persona}`}>
                          <td className="font-mono font-semibold tabular-nums text-blue-700">
                            {p.id_persona}
                          </td>
                          {respuesta.modo === 'idsocio' && (
                            <td className="font-mono tabular-nums">{p.idsocio ?? '-'}</td>
                          )}
                          <td className="font-mono tabular-nums">{p.documento_nro ?? '-'}</td>
                          <td>{p.apellido ?? '-'}</td>
                          <td>{p.nombre ?? '-'}</td>
                          <td className="font-mono tabular-nums">{p.cuil ?? '-'}</td>
                          <td className="tabular-nums">{p.fechaalta ?? '-'}</td>
                          <td>{p.idestadopersona ?? '-'}</td>
                          <td>{p.mail ?? '-'}</td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            )}

            {totalPaginas > 1 && (
              <div className="reportes-paginacion">
                <button
                  type="button"
                  disabled={paginaActual <= 1}
                  onClick={() => setPagina((prev) => Math.max(1, prev - 1))}
                >
                  Anterior
                </button>
                <span>
                  Página {paginaActual} de {totalPaginas}
                </span>
                <button
                  type="button"
                  disabled={paginaActual >= totalPaginas}
                  onClick={() => setPagina((prev) => Math.min(totalPaginas, prev + 1))}
                >
                  Siguiente
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
