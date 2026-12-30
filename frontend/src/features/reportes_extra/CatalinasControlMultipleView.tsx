import { useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import {
  FILTROS_MULTIPLE_INICIALES,
  TITULO_AVISO,
  TITULO_GRUPO,
  armarRegistro,
  claveFila,
  construirTablaGrupo,
  detectarRepetidasEntreArchivos,
  enCsvSinAplicar,
  esExcelDeCarpeta,
  etiquetaEstadoMultiple,
  filasParaCsv,
  filtrarFilasMultiple,
  integrarLotes,
  nombreExportacion,
  pagoDudoso,
  relacionCuotaHaber,
  resumirAvisos,
} from './catalinasControlMultiple';
import type {
  CatalinasControlMultipleResponse,
  EstadoFiltroMultiple,
  FilaControlMultiple,
  FiltroAviso,
  FiltrosControlMultiple,
  GrupoControlMultiple,
} from './catalinasControlMultiple';
import {
  construirCsvImputacionCatalinas,
  descargarCsvTexto,
} from './catalinasControlSimple';
import { leerArchivoRendicionCatalinas } from './catalinasExcelParser';
import type { LoteExcelCargado } from './catalinasExcelParser';
import {
  anularImputacionesCatalinas,
  controlarExcelMultipleCatalinas,
  registrarImputacionesCatalinas,
} from './reportesExtraApi';

const POR_PAGINA = 50;
const GRUPOS: GrupoControlMultiple[] = ['IMPUTABLE', 'REVISAR', 'COBRADO'];

const COLOR_GRUPO: Record<GrupoControlMultiple, string> = {
  IMPUTABLE: '!text-[#166534]',
  REVISAR: '!text-[#92400e]',
  COBRADO: '!text-[#334155]',
};
const BADGE_GRUPO: Record<GrupoControlMultiple, string> = {
  IMPUTABLE: 'reportes-estado reportes-estado-pagada',
  REVISAR: 'reportes-estado reportes-estado-pendiente',
  COBRADO: 'reportes-estado',
};

const ENLACE = 'cursor-pointer border-0 bg-transparent p-0 text-[#1d4ed8] underline';

function formatearPeriodo(periodo: string): string {
  return periodo.length === 6 ? `${periodo.slice(0, 4)}-${periodo.slice(4, 6)}` : periodo;
}

function cantidad(n: number, singular = 'fila', plural = 'filas'): string {
  return `${n.toLocaleString('es-AR')} ${n === 1 ? singular : plural}`;
}

interface Props {
  selectorReporte?: ReactNode;
}

export function CatalinasControlMultipleView({ selectorReporte }: Props) {
  const inputArchivosRef = useRef<HTMLInputElement | null>(null);
  const inputCarpetaRef = useRef<HTMLInputElement | null>(null);
  const [lotes, setLotes] = useState<LoteExcelCargado[]>([]);
  const [haberEstricto, setHaberEstricto] = useState(false);
  const [toleranciaPorcentaje, setToleranciaPorcentaje] = useState('5');
  const [respuesta, setRespuesta] = useState<CatalinasControlMultipleResponse | null>(null);
  const [filtros, setFiltros] = useState<FiltrosControlMultiple>(FILTROS_MULTIPLE_INICIALES);
  const [pagina, setPagina] = useState(1);
  const [leyendo, setLeyendo] = useState(false);
  const [consultando, setConsultando] = useState(false);
  const [exportando, setExportando] = useState(false);
  const [avisos, setAvisos] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [guardando, setGuardando] = useState(false);
  const [aviso, setAviso] = useState<string | null>(null);
  // Filas ya confirmadas o descartadas: el cálculo se actualiza recién al volver a controlar.
  const [resueltas, setResueltas] = useState<Set<string>>(new Set());

  const ocupado = leyendo || consultando || guardando;

  const cambiarFiltros = (cambio: Partial<FiltrosControlMultiple>) => {
    setFiltros((prev) => ({ ...prev, ...cambio }));
    setPagina(1);
  };

  const cambiarLotes = (siguientes: LoteExcelCargado[]) => {
    setLotes(siguientes);
    setRespuesta(null);
    setAviso(null);
    setResueltas(new Set());
    setFiltros(FILTROS_MULTIPLE_INICIALES);
    setPagina(1);
  };

  const agregarArchivos = async (event: React.ChangeEvent<HTMLInputElement>, deCarpeta: boolean) => {
    const input = event.target;
    const elegidos = Array.from(input.files ?? []);
    if (elegidos.length === 0) return;
    const archivos = deCarpeta ? elegidos.filter((f) => esExcelDeCarpeta(f.name)) : elegidos;

    setLeyendo(true);
    setError(null);
    const leidos: LoteExcelCargado[] = [];
    const mensajes: string[] = [];
    if (deCarpeta && archivos.length === 0) mensajes.push('La carpeta no tiene archivos .xlsx.');
    for (const file of archivos) {
      try {
        const parsed = await leerArchivoRendicionCatalinas(file);
        if (parsed.lote) leidos.push(parsed.lote);
        else mensajes.push(parsed.error ?? `No se pudo leer "${file.name}".`);
      } catch {
        mensajes.push(`No se pudo leer "${file.name}". Verifique que no esté dañado ni con clave.`);
      }
    }
    const integrado = integrarLotes(lotes, leidos);
    if (integrado.lotes.length > lotes.length) cambiarLotes(integrado.lotes);
    setAvisos([...mensajes, ...integrado.avisos]);
    input.value = '';
    setLeyendo(false);
  };

  const quitarTodos = () => {
    cambiarLotes([]);
    setAvisos([]);
    setError(null);
  };

  const ejecutarControl = async (conservarFiltros = false) => {
    if (lotes.length === 0) return;
    const pct = Number(toleranciaPorcentaje.replace(',', '.'));
    if (!toleranciaPorcentaje.trim() || !Number.isFinite(pct) || pct < 0 || pct > 100) {
      setError('El porcentaje flexible debe estar entre 0 y 100.');
      return;
    }
    setConsultando(true);
    setError(null);
    setRespuesta(null);
    try {
      const data = await controlarExcelMultipleCatalinas({
        filas: lotes.flatMap((l) => l.filas),
        haber_estricto: haberEstricto,
        tolerancia_pct: Number((pct / 100).toFixed(4)),
      });
      setRespuesta(data);
      setResueltas(new Set());
      if (!conservarFiltros) {
        const hayImputables = data.filas.some((f) => f.grupo === 'IMPUTABLE');
        setFiltros({ ...FILTROS_MULTIPLE_INICIALES, grupo: hayImputables ? 'IMPUTABLE' : 'todos' });
      }
      setPagina(1);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudieron controlar los Excel contra Oracle.');
    } finally {
      setConsultando(false);
    }
  };

  const repetidas = useMemo(() => detectarRepetidasEntreArchivos(lotes), [lotes]);
  const filasFiltradas = useMemo(
    () => (respuesta ? filtrarFilasMultiple(respuesta.filas, filtros) : []),
    [respuesta, filtros]
  );
  const csv = useMemo(() => filasParaCsv(filasFiltradas), [filasFiltradas]);
  const avisosPartes = useMemo(() => resumirAvisos(respuesta?.filas ?? []), [respuesta]);
  const pagosAConfirmar = (respuesta?.filas ?? []).filter(
    (f) => pagoDudoso(f) && !resueltas.has(claveFila(f))
  );
  const pagosALaVista = filasFiltradas.filter(
    (f) => f.pago_a_confirmar && !resueltas.has(claveFila(f))
  );
  // Las cobradas en otro período también se pueden guardar, para que otro Excel no tome su pago.
  const sinGuardar = (respuesta?.filas ?? []).filter(
    (f) => f.pago_a_confirmar && f.grupo === 'COBRADO' && !resueltas.has(claveFila(f))
  );
  const puedeConfirmar =
    pagosALaVista.length > 0 &&
    (filtros.estado === 'PAGO_A_CONFIRMAR' ||
      filtros.estado === 'OTRO_PERIODO' ||
      filtros.busqueda.trim() !== '');
  const enCsv = (respuesta?.filas ?? []).filter(enCsvSinAplicar);
  const verEstado = (estado: EstadoFiltroMultiple) =>
    cambiarFiltros({ ...FILTROS_MULTIPLE_INICIALES, estado });
  const csvConAviso = csv.filas.filter((f) => f.aviso).length;
  const verAvisos = (aviso: FiltroAviso) => cambiarFiltros({ ...FILTROS_MULTIPLE_INICIALES, aviso });
  const totalCsv = respuesta
    ? respuesta.resumen.imputable_exacto.cantidad + respuesta.resumen.imputable_flexible.cantidad
    : 0;
  const hayFiltros =
    filtros.grupo !== 'todos' ||
    filtros.archivo !== '' ||
    filtros.estado !== 'todos' ||
    filtros.aviso !== 'todos' ||
    filtros.busqueda.trim() !== '';

  const totalPaginas = Math.max(1, Math.ceil(filasFiltradas.length / POR_PAGINA));
  const paginaActual = Math.min(pagina, totalPaginas);
  const inicio = (paginaActual - 1) * POR_PAGINA;
  const totalFilas = lotes.reduce((acc, l) => acc + l.cantidadFilas, 0);
  const totalImporte = lotes.reduce((acc, l) => acc + l.importeTotal, 0);

  const exportarCsv = async () => {
    if (csv.filas.length === 0 || ocupado) return;
    const filas = csv.filas;
    setGuardando(true);
    setError(null);
    try {
      // Primero se registra: si otra persona ya bajó alguna de estas filas, no hay CSV.
      const { operacion } = await registrarImputacionesCatalinas(armarRegistro('CSV', filas));
      try {
        descargarCsvTexto(
          construirCsvImputacionCatalinas(filas),
          `${nombreExportacion('imputacion_catalinas', filas, new Date())}.csv`
        );
      } catch (err) {
        await anularImputacionesCatalinas(operacion);
        throw err;
      }
      setAviso(`CSV descargado: ${cantidad(filas.length)} en el historial. No se vuelven a proponer.`);
      await ejecutarControl();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo registrar la imputación; no se descargó el CSV.');
    } finally {
      setGuardando(false);
    }
  };

  const resolverPagos = async (origen: 'CONFIRMADA' | 'DESCARTADA', filas: FilaControlMultiple[]) => {
    if (filas.length === 0 || ocupado) return;
    const pregunta =
      origen === 'CONFIRMADA'
        ? `¿Confirmás que ${cantidad(filas.length)} ya se ${filas.length === 1 ? 'pagó' : 'pagaron'} con el pago que se muestra? No se van a imputar.`
        : 'Si el pago no es de esta fila, se va a poder imputar en otra cuota. ¿Descartar el pago?';
    if (!window.confirm(pregunta)) return;
    setGuardando(true);
    setError(null);
    try {
      await registrarImputacionesCatalinas(armarRegistro(origen, filas));
      setResueltas((prev) => new Set([...prev, ...filas.map(claveFila)]));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo guardar en el historial.');
    } finally {
      setGuardando(false);
    }
  };

  const anularOperacion = async (fila: FilaControlMultiple) => {
    if (!fila.imputacion || ocupado) return;
    const { operacion } = fila.imputacion;
    const total = respuesta?.filas.filter((f) => f.imputacion?.operacion === operacion).length ?? 1;
    const esCsv = fila.imputacion.origen === 'CSV';
    const pregunta = esCsv
      ? `Sólo si ese CSV no se cargó en el sistema. Se anula completo (${cantidad(total)} a la vista) y esas filas se vuelven a proponer. ¿Anular?`
      : '¿Deshacer la decisión de esta fila? Se vuelve a evaluar como si nadie la hubiera mirado.';
    if (!window.confirm(pregunta)) {
      return;
    }
    setGuardando(true);
    setError(null);
    try {
      await anularImputacionesCatalinas(operacion);
      setAviso(
        esCsv ? 'CSV anulado: sus filas se vuelven a evaluar.' : 'Decisión deshecha: la fila se vuelve a evaluar.'
      );
      await ejecutarControl(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'No se pudo anular.');
    } finally {
      setGuardando(false);
    }
  };

  const exportarExcel = async () => {
    if (filasFiltradas.length === 0) return;
    setExportando(true);
    try {
      const ExcelJS = (await import('exceljs')).default;
      const libro = new ExcelJS.Workbook();
      for (const grupo of GRUPOS) {
        const tabla = construirTablaGrupo(grupo, filasFiltradas);
        if (tabla.filas.length > 0) agregarTablaExcel(libro, tabla.titulo, tabla);
      }
      await descargarLibroExcel(
        libro,
        `${nombreExportacion('control_multiple', filasFiltradas, new Date())}.xlsx`
      );
    } catch (err) {
      setError(err instanceof Error ? `No se pudo generar el Excel: ${err.message}` : 'Error al exportar.');
    } finally {
      setExportando(false);
    }
  };

  const tarjetas = respuesta && [
    {
      grupo: 'IMPUTABLE' as const,
      importe:
        respuesta.resumen.imputable_exacto.importe_csv + respuesta.resumen.imputable_flexible.importe_csv,
      detalle: `${cantidad(totalCsv)} · ${respuesta.resumen.imputable_exacto.cantidad} exacto · ${respuesta.resumen.imputable_flexible.cantidad} flexible`,
    },
    {
      grupo: 'REVISAR' as const,
      importe: respuesta.resumen.revisar.importe,
      detalle: `${cantidad(respuesta.resumen.revisar.cantidad)} · no van al CSV`,
    },
    {
      grupo: 'COBRADO' as const,
      importe: respuesta.resumen.cobrado.importe,
      detalle: `${cantidad(respuesta.resumen.cobrado.cantidad)} · ${respuesta.resumen.cobrado_otro_periodo.cantidad} en otro período`,
    },
  ];

  return (
    <>
      <form className="reportes-filtros" onSubmit={(e) => {
          e.preventDefault();
          setAviso(null);
          if (!ocupado) void ejecutarControl();
        }}>
        {selectorReporte}

        <div className="flex flex-col gap-[.4rem] text-[.8rem] font-semibold">
          <span>Excel de rendición</span>
          <div className="flex gap-2">
            <button
              type="button"
              className="min-h-[40px] cursor-pointer rounded-[7px] border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700"
              disabled={ocupado}
              onClick={() => inputArchivosRef.current?.click()}
            >
              Agregar archivos
            </button>
            <button
              type="button"
              className="min-h-[40px] cursor-pointer rounded-[7px] border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700"
              title="Toma todos los .xlsx de la carpeta y sus subcarpetas"
              disabled={ocupado}
              onClick={() => inputCarpetaRef.current?.click()}
            >
              Agregar carpeta
            </button>
          </div>
          <input
            ref={inputArchivosRef}
            type="file"
            accept=".xlsx,.csv,.txt"
            multiple
            hidden
            aria-label="Agregar archivos"
            onChange={(e) => void agregarArchivos(e, false)}
          />
          <input
            ref={(el) => {
              inputCarpetaRef.current = el;
              el?.setAttribute('webkitdirectory', '');
            }}
            type="file"
            multiple
            hidden
            aria-label="Agregar carpeta"
            onChange={(e) => void agregarArchivos(e, true)}
          />
        </div>

        <label>
          Haber estricto
          <select
            value={haberEstricto ? 'S' : 'N'}
            disabled={ocupado}
            onChange={(e) => setHaberEstricto(e.target.value === 'S')}
          >
            <option value="N">No (buscar también en posteriores)</option>
            <option value="S">Sí (solo el haber de cada fila)</option>
          </select>
        </label>

        <label title="Siempre se acepta una diferencia de hasta $100, aunque supere el porcentaje.">
          Porcentaje flexible (%)
          <input
            type="number"
            min="0"
            max="100"
            step="0.5"
            value={toleranciaPorcentaje}
            disabled={ocupado}
            onChange={(e) => setToleranciaPorcentaje(e.target.value)}
          />
        </label>

        <button type="submit" className="reportes-primario" disabled={ocupado || lotes.length === 0}>
          {consultando
            ? 'Consultando Oracle...'
            : lotes.length > 1
            ? `Controlar ${lotes.length} Excel`
            : 'Controlar Excel'}
        </button>
      </form>

      {error && <div className="reportes-error">{error}</div>}
      {aviso && <div className="reportes-advertencia">{aviso}</div>}
      {avisos.length > 0 && (
        <div className="reportes-advertencia">
          {avisos.map((a) => (
            <div key={a}>{a}</div>
          ))}
        </div>
      )}
      {repetidas.filas > 0 && (
        <div className="reportes-advertencia">
          <strong>Posible reenvío:</strong> {cantidad(repetidas.filas)} con la misma persona, importe y
          mes en más de un archivo ({repetidas.archivos.join(', ')}). Si no figuran cobradas, van a{' '}
          <em>Revisar a ojo</em> y no al CSV.
        </div>
      )}

      {tarjetas && (
        <div className="reportes-resumen">
          {tarjetas.map((t) => (
            <button
              key={t.grupo}
              type="button"
              aria-pressed={filtros.grupo === t.grupo}
              className={`flex cursor-pointer flex-col gap-2 rounded-xl border bg-white p-5 text-left ${
                filtros.grupo === t.grupo
                  ? 'border-blue-600 ring-1 ring-blue-600'
                  : 'border-slate-200 hover:border-slate-400'
              }`}
              onClick={() =>
                cambiarFiltros({
                  grupo: filtros.grupo === t.grupo ? 'todos' : t.grupo,
                  estado: 'todos',
                  aviso: 'todos',
                })
              }
            >
              <span>{TITULO_GRUPO[t.grupo]}</span>
              <strong className={COLOR_GRUPO[t.grupo]}>{formatPesos(t.importe)}</strong>
              <span>{t.detalle}</span>
            </button>
          ))}
        </div>
      )}

      {respuesta && (pagosAConfirmar.length > 0 || sinGuardar.length > 0 || enCsv.length > 0 || resueltas.size > 0) && (
        <div className="reportes-advertencia flex flex-col gap-1 text-sm">
          <strong>Antes de imputar</strong>
          {pagosAConfirmar.length > 0 && (
            <div>
              {cantidad(pagosAConfirmar.length)} pueden estar ya pagadas: hay un pago que coincide, pero
              puede ser de otra fila. No van al CSV hasta que alguien lo confirme o lo descarte.{' '}
              <button type="button" className={ENLACE} onClick={() => verEstado('PAGO_A_CONFIRMAR')}>
                Ver
              </button>
            </div>
          )}
          {pagosAConfirmar.length > 0 && respuesta.meses_sin_excel.length > 0 && (
            <div>
              Sin Excel cargado: <strong>{respuesta.meses_sin_excel.join(', ')}</strong>. Un pago de esos
              meses, o anterior al primer Excel, puede coincidir con una fila que no es la suya.
            </div>
          )}
          {sinGuardar.length > 0 && (
            <div>
              {cantidad(sinGuardar.length)} cobradas en otro período sin guardar en el historial. Al
              confirmarlas, un Excel que se cargue después no puede tomar su pago.{' '}
              <button type="button" className={ENLACE} onClick={() => verEstado('OTRO_PERIODO')}>
                Ver
              </button>
            </div>
          )}
          {enCsv.length > 0 && (
            <div>
              {cantidad(enCsv.length)} ya registradas que todavía no figuran en Oracle.{' '}
              <button type="button" className={ENLACE} onClick={() => verEstado('EN_CSV')}>
                Ver
              </button>
            </div>
          )}
          {resueltas.size > 0 && (
            <div>
              {cantidad(resueltas.size, 'decisión guardada', 'decisiones guardadas')}.{' '}
              <button
                type="button"
                className={ENLACE}
                disabled={ocupado}
                onClick={() => void ejecutarControl(true)}
              >
                Volver a controlar para actualizar
              </button>
            </div>
          )}
        </div>
      )}

      {(avisosPartes.grupos > 0 || avisosPartes.pendientes > 0 || avisosPartes.repetidas > 0) && (
        <div className="reportes-advertencia flex flex-col gap-1 text-sm">
          <strong>Cuotas rendidas en partes</strong>
          {avisosPartes.grupos > 0 && (
            <div>
              {cantidad(avisosPartes.grupos, 'grupo de filas suma', 'grupos de filas suman')} una cuota
              completa; {avisosPartes.gruposDisponibles} con esa cuota impaga y sin asignar.{' '}
              <button type="button" className={ENLACE} onClick={() => verAvisos('COMPLETA_CUOTA')}>
                Ver todos
              </button>
              {avisosPartes.gruposDisponibles > 0 && (
                <>
                  {' · '}
                  <button type="button" className={ENLACE} onClick={() => verAvisos('CUOTA_DISPONIBLE')}>
                    Ver con cuota impaga
                  </button>
                </>
              )}
            </div>
          )}
          {avisosPartes.pendientes > 0 && (
            <div>
              {cantidad(avisosPartes.pendientes)} con un resto que todavía no llegó, por{' '}
              {formatPesos(avisosPartes.faltaPendiente)}. Puede venir en una próxima rendición.{' '}
              <button type="button" className={ENLACE} onClick={() => verAvisos('RESTO_PENDIENTE')}>
                Ver
              </button>
            </div>
          )}
          {avisosPartes.repetidas > 0 && (
            <div>
              {cantidad(avisosPartes.repetidas)} con la misma diferencia repetida en el préstamo.{' '}
              <button type="button" className={ENLACE} onClick={() => verAvisos('DIFERENCIA_REPETIDA')}>
                Ver
              </button>
            </div>
          )}
        </div>
      )}

      {lotes.length > 0 && (
        <div className="reportes-resultado mb-5">
          <div className="reportes-barra !py-3">
            <div className="text-sm text-slate-700">
              <strong>{cantidad(lotes.length, 'archivo', 'archivos')}</strong> · {cantidad(totalFilas)} ·
              Total <strong>{formatPesos(totalImporte)}</strong>
            </div>
            <button
              type="button"
              className="cursor-pointer rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700"
              disabled={ocupado}
              onClick={quitarTodos}
            >
              Quitar todos
            </button>
          </div>
          <div className="reportes-tabla !max-h-[300px]" tabIndex={0} aria-label="Archivos cargados">
            <table>
              <thead>
                <tr>
                  <th>Archivo</th>
                  <th>Haber</th>
                  <th className="reportes-numerico">Filas</th>
                  <th className="reportes-numerico">Total</th>
                  {respuesta && (
                    <>
                      <th className="reportes-numerico">Listo para imputar</th>
                      <th className="reportes-numerico">Revisar a ojo</th>
                      <th className="reportes-numerico">Ya cobrado</th>
                    </>
                  )}
                  <th />
                </tr>
              </thead>
              <tbody>
                {lotes.map((l) => {
                  const r = respuesta?.archivos.find((a) => a.archivo === l.archivo);
                  const haberes = [...new Set(l.fechasDetectadas.map((f) => f.slice(0, 7)))];
                  return (
                    <tr key={l.id}>
                      <td>
                        {respuesta ? (
                          <button
                            type="button"
                            className={`cursor-pointer border-0 bg-transparent p-0 text-left text-[#1d4ed8] underline ${
                              filtros.archivo === l.archivo ? 'font-bold' : ''
                            }`}
                            title="Ver sólo este archivo"
                            onClick={() =>
                              cambiarFiltros({ archivo: filtros.archivo === l.archivo ? '' : l.archivo })
                            }
                          >
                            {l.archivo}
                          </button>
                        ) : (
                          l.archivo
                        )}
                      </td>
                      <td>{haberes.join(', ')}</td>
                      <td className="reportes-numerico">{l.cantidadFilas.toLocaleString('es-AR')}</td>
                      <td className="reportes-numerico">{formatPesos(l.importeTotal)}</td>
                      {r && (
                        <>
                          <td className="reportes-numerico">
                            {r.imputable_exacto.cantidad + r.imputable_flexible.cantidad}
                          </td>
                          <td className="reportes-numerico">{r.revisar.cantidad}</td>
                          <td className="reportes-numerico">{r.cobrado.cantidad}</td>
                        </>
                      )}
                      <td className="text-right">
                        <button
                          type="button"
                          className="cursor-pointer border-0 bg-transparent text-xs text-red-700 underline"
                          aria-label={`Quitar ${l.archivo}`}
                          disabled={ocupado}
                          onClick={() => cambiarLotes(lotes.filter((x) => x.id !== l.id))}
                        >
                          Quitar
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {lotes.length === 0 && !leyendo && (
        <div className="reportes-vacio">
          Agregue uno o varios Excel de rendición, o una carpeta completa. Se controlan juntos para que
          un mismo pago o cuota no se use dos veces.
        </div>
      )}
      {leyendo && <div className="reportes-vacio">Leyendo archivos...</div>}
      {consultando && (
        <div className="reportes-vacio">Verificando {cantidad(totalFilas)} contra Oracle...</div>
      )}

      {respuesta && (
        <>
          {respuesta.haber_estricto && respuesta.periodos_sin_lote.length > 0 && (
            <div className="reportes-advertencia">
              No hay lote cargado en Oracle para{' '}
              <strong>{respuesta.periodos_sin_lote.map(formatearPeriodo).join(', ')}</strong>. Con{' '}
              <em>Haber estricto = No</em> también se busca en períodos posteriores.
            </div>
          )}

          <div className="reportes-resultado">
            <div className="reportes-barra">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Filtrar grupo"
                  value={filtros.grupo}
                  onChange={(e) =>
                    cambiarFiltros({
                      grupo: e.target.value as FiltrosControlMultiple['grupo'],
                      estado: 'todos',
                    })
                  }
                >
                  <option value="todos">Todos los grupos</option>
                  {GRUPOS.map((g) => (
                    <option key={g} value={g}>
                      {TITULO_GRUPO[g]}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filtrar archivo"
                  className="max-w-[260px]"
                  value={filtros.archivo}
                  onChange={(e) => cambiarFiltros({ archivo: e.target.value })}
                >
                  <option value="">Todos los archivos</option>
                  {respuesta.archivos.map((a) => (
                    <option key={a.archivo} value={a.archivo}>
                      {a.archivo}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Filtrar estado"
                  value={filtros.estado}
                  onChange={(e) => cambiarFiltros({ estado: e.target.value as EstadoFiltroMultiple })}
                >
                  <option value="todos">Todos los estados</option>
                  {(filtros.grupo === 'todos' || filtros.grupo === 'IMPUTABLE') && (
                    <>
                      <option value="IMPORTE_EXACTO">Importe exacto</option>
                      <option value="DENTRO_FLEXIBLE">Dentro del flexible</option>
                    </>
                  )}
                  {(filtros.grupo === 'todos' || filtros.grupo === 'REVISAR') && (
                    <>
                      <option value="PAGO_A_CONFIRMAR">Pago por confirmar</option>
                      <option value="EN_CSV">En CSV, sin aplicar</option>
                      <option value="POSIBLE_REENVIO">Posible reenvío</option>
                    </>
                  )}
                  {(filtros.grupo === 'todos' || filtros.grupo === 'COBRADO') && (
                    <option value="OTRO_PERIODO">Cobrado en otro período</option>
                  )}
                </select>
                <select
                  aria-label="Filtrar avisos"
                  value={filtros.aviso}
                  onChange={(e) => cambiarFiltros({ aviso: e.target.value as FiltroAviso })}
                >
                  <option value="todos">Con y sin avisos</option>
                  <option value="SIN_AVISO">Sin avisos</option>
                  <option value="COMPLETA_CUOTA">Completa cuota</option>
                  <option value="CUOTA_DISPONIBLE">Completa cuota impaga</option>
                  <option value="RESTO_PENDIENTE">Resto pendiente</option>
                  <option value="DIFERENCIA_REPETIDA">Diferencia repetida</option>
                </select>
                <input
                  type="search"
                  aria-label="Buscar"
                  placeholder="Buscar DNI, persona, préstamo..."
                  value={filtros.busqueda}
                  onChange={(e) => cambiarFiltros({ busqueda: e.target.value })}
                />
                {hayFiltros && (
                  <button
                    type="button"
                    className="cursor-pointer border-0 bg-transparent text-xs text-[#1d4ed8] underline"
                    onClick={() => cambiarFiltros(FILTROS_MULTIPLE_INICIALES)}
                  >
                    Limpiar filtros
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-3">
                <div className="text-right text-xs text-slate-600" aria-live="polite">
                  <div>
                    {filasFiltradas.length.toLocaleString('es-AR')} de{' '}
                    {respuesta.filas.length.toLocaleString('es-AR')} filas a la vista · margen{' '}
                    {(respuesta.tolerancia_pct * 100).toLocaleString('es-AR')}%
                  </div>
                  <div>
                    CSV: <strong>{csv.filas.length}</strong> de {totalCsv} imputables ·{' '}
                    <strong>{formatPesos(csv.importe)}</strong>
                    {csvConAviso > 0 && ` · ${csvConAviso} con aviso`}
                  </div>
                </div>
                <button
                  type="button"
                  className="reportes-excel"
                  title="Sólo las filas listas para imputar de lo que está filtrado (prestador, préstamo, haber, importe)"
                  disabled={csv.filas.length === 0 || ocupado}
                  onClick={() => void exportarCsv()}
                >
                  Descargar CSV ({csv.filas.length})
                </button>
                {puedeConfirmar && (
                  <button
                    type="button"
                    className="min-h-[40px] cursor-pointer rounded-[7px] border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700"
                    title="Confirma que todas las filas filtradas ya se pagaron con el pago que muestran"
                    disabled={ocupado}
                    onClick={() => void resolverPagos('CONFIRMADA', pagosALaVista)}
                  >
                    Confirmar los {pagosALaVista.length} pagos
                  </button>
                )}
                <button
                  type="button"
                  className="min-h-[40px] cursor-pointer rounded-[7px] border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700"
                  title="Todo lo filtrado, con una hoja por grupo"
                  disabled={filasFiltradas.length === 0 || exportando}
                  onClick={() => void exportarExcel()}
                >
                  {exportando ? 'Exportando...' : 'Excel'}
                </button>
              </div>
            </div>

            <div className="reportes-tabla" tabIndex={0} aria-label="Control Múltiple Catalinas">
              <table>
                <thead>
                  <tr>
                    <th>Fecha</th>
                    <th>DNI</th>
                    <th>Persona</th>
                    <th className="reportes-numerico">Importe Excel</th>
                    <th>Estado</th>
                    <th>Préstamo</th>
                    <th>Cuota</th>
                    <th className="reportes-numerico">A imputar</th>
                    <th>Detalle / Error Oracle</th>
                    <th>Archivo</th>
                  </tr>
                </thead>
                <tbody>
                  {filasFiltradas.length === 0 && (
                    <tr>
                      <td colSpan={10} className="reportes-sin-datos">
                        No hay filas con estos filtros.
                      </td>
                    </tr>
                  )}
                  {filasFiltradas.slice(inicio, inicio + POR_PAGINA).map((f) => {
                    const relacion = relacionCuotaHaber(f);
                    return (
                      <tr key={`${f.archivo}-${f.fila_excel}`}>
                        <td>{f.fecha}</td>
                        <td>{f.dni}</td>
                        <td>{f.nombre ?? '-'}</td>
                        <td className="reportes-numerico font-semibold">{formatPesos(f.importe)}</td>
                        <td>
                          <span className={BADGE_GRUPO[f.grupo]}>
                            {etiquetaEstadoMultiple(f)}
                          </span>
                        </td>
                        <td>{f.idprestamo ? `#${f.idprestamo}` : '-'}</td>
                        <td>
                          {f.cuota_periodo ?? '-'}
                          {f.numero_cuota && (
                            <div className="text-xs text-slate-500">N° {f.numero_cuota}</div>
                          )}
                          {relacion && relacion !== 'mismo mes' && (
                            <div className="text-xs text-amber-800">{relacion} al haber</div>
                          )}
                        </td>
                        <td className="reportes-numerico font-semibold">
                          {f.importe_imputacion_csv !== null ? formatPesos(f.importe_imputacion_csv) : '-'}
                        </td>
                        <td className="min-w-[430px] max-w-[430px] !whitespace-normal text-xs">
                          {f.detalle_oracle}
                          {pagoDudoso(f) &&
                            (resueltas.has(claveFila(f)) ? (
                              <div className="mt-1 font-semibold text-slate-600">
                                Guardado. Volvé a controlar para actualizar.
                              </div>
                            ) : (
                              <div className="mt-1 flex gap-3">
                                <button
                                  type="button"
                                  className={ENLACE}
                                  disabled={ocupado}
                                  onClick={() => void resolverPagos('CONFIRMADA', [f])}
                                >
                                  Es de esta fila
                                </button>
                                <button
                                  type="button"
                                  className={ENLACE}
                                  disabled={ocupado}
                                  onClick={() => void resolverPagos('DESCARTADA', [f])}
                                >
                                  No es de esta fila
                                </button>
                              </div>
                            ))}
                          {enCsvSinAplicar(f) && f.imputacion?.origen === 'CSV' && (
                            <div className="mt-1">
                              <button
                                type="button"
                                className={ENLACE}
                                disabled={ocupado}
                                onClick={() => void anularOperacion(f)}
                              >
                                Anular: no se cargó
                              </button>
                            </div>
                          )}
                          {f.imputacion && f.imputacion.origen !== 'CSV' && (
                            <div className="mt-1">
                              {f.imputacion.origen === 'DESCARTADA' &&
                                `Pago descartado por ${f.imputacion.usuario}. `}
                              <button
                                type="button"
                                className={ENLACE}
                                disabled={ocupado}
                                onClick={() => void anularOperacion(f)}
                              >
                                {f.imputacion.origen === 'DESCARTADA'
                                  ? 'Deshacer descarte'
                                  : 'Deshacer confirmación'}
                              </button>
                            </div>
                          )}
                          {f.aviso && (
                            <div className="mt-1 text-[#92400e]">
                              <strong>{TITULO_AVISO[f.aviso.tipo]}:</strong> {f.aviso.texto}
                            </div>
                          )}
                          {f.idcobro && !pagoDudoso(f) && (
                            <div className="text-slate-500">
                              Lote #{f.idcobro}
                              {f.periodo_haber_lote && ` · haber ${formatearPeriodo(f.periodo_haber_lote)}`}
                            </div>
                          )}
                        </td>
                        <td className="text-xs">
                          {f.archivo}
                          <div className="text-slate-500">Fila {f.fila_excel}</div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {totalPaginas > 1 && (
              <div className="reportes-paginacion">
                <button type="button" disabled={paginaActual <= 1} onClick={() => setPagina(paginaActual - 1)}>
                  Anterior
                </button>
                <span>
                  Página {paginaActual} de {totalPaginas}
                </span>
                <button
                  type="button"
                  disabled={paginaActual >= totalPaginas}
                  onClick={() => setPagina(paginaActual + 1)}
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
