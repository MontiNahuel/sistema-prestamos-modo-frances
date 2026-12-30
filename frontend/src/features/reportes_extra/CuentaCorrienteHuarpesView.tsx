import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { ReactNode } from 'react';
import { formatPesos } from '../../utils/formatters';
import { agregarTablaExcel, descargarLibroExcel } from '../reportes/exportarReporte';
import { esExcelDeCarpeta } from './catalinasControlMultiple';
import { leerArchivoRendicionCatalinas } from './catalinasExcelParser';
import {
  FILTROS_CUENTA_INICIALES,
  GRUPOS_CUENTA,
  TITULO_ESTADO,
  construirTablasCuenta,
  cuotaParaMirar,
  etiquetaFila,
  filaParaMirar,
  filtrarPersonas,
  formatearHaber,
} from './cuentaCorrienteHuarpes';
import type {
  CuentaCorrienteResponse,
  EstadoCuenta,
  FiltrosCuenta,
  GuardarRendicionesPayload,
  PersonaCuenta,
  RendicionResumen,
  ResultadoGuardado,
} from './cuentaCorrienteHuarpes';
import {
  calcularCuentaCorriente,
  guardarRendiciones,
  listarRendiciones,
  quitarRendicion,
} from './reportesExtraApi';

const BOTON =
  'min-h-[40px] cursor-pointer rounded-[7px] border border-slate-300 bg-white px-3 text-sm font-semibold text-slate-700 disabled:cursor-default disabled:opacity-60';
const ENLACE = 'cursor-pointer border-0 bg-transparent p-0 text-[#1d4ed8] underline';

const BADGE: Record<EstadoCuenta, string> = {
  CIERRA: 'reportes-estado reportes-estado-pagada',
  A_CONFIRMAR: 'reportes-estado',
  CON_DIFERENCIA: 'reportes-estado',
  POR_IMPUTAR: 'reportes-estado reportes-estado-pendiente',
  RENDIDO_SIN_CUOTA: 'reportes-estado reportes-estado-pendiente',
  APLICADO_SIN_FILA: 'reportes-estado reportes-estado-pendiente',
  REVISAR: 'reportes-estado reportes-estado-pendiente',
};

type ExcelLeido = GuardarRendicionesPayload['archivos'][number];

function cantidad(n: number, singular: string, plural: string): string {
  return `${n.toLocaleString('es-AR')} ${n === 1 ? singular : plural}`;
}

function mensajeError(err: unknown, alternativa: string): string {
  return err instanceof Error ? err.message : alternativa;
}

interface Props {
  selectorReporte?: ReactNode;
}

export function CuentaCorrienteHuarpesView({ selectorReporte }: Props) {
  const inputArchivosRef = useRef<HTMLInputElement | null>(null);
  const inputCarpetaRef = useRef<HTMLInputElement | null>(null);
  const detalleRef = useRef<HTMLDivElement | null>(null);
  const [rendiciones, setRendiciones] = useState<RendicionResumen[]>([]);
  const [respuesta, setRespuesta] = useState<CuentaCorrienteResponse | null>(null);
  const [desactualizado, setDesactualizado] = useState(false);
  // Excel de un mes que ya tenía otro: falta que la persona diga qué hacer.
  const [aDefinir, setADefinir] = useState<{ excel: ExcelLeido; resultado: ResultadoGuardado }[]>([]);
  const [filtros, setFiltros] = useState<FiltrosCuenta>(FILTROS_CUENTA_INICIALES);
  const [elegida, setElegida] = useState<string | null>(null);
  const [verTodo, setVerTodo] = useState(false);
  const [tarea, setTarea] = useState<'lista' | 'archivos' | 'cuentas' | 'exportar' | null>('lista');
  const [avisos, setAvisos] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  const ocupado = tarea !== null;

  const recargarLista = useCallback(async () => {
    setRendiciones(await listarRendiciones());
  }, []);

  useEffect(() => {
    let vigente = true;
    listarRendiciones()
      .then((lista) => vigente && setRendiciones(lista))
      .catch((err) => vigente && setError(mensajeError(err, 'No se pudo leer la lista de Excel.')))
      .finally(() => vigente && setTarea(null));
    return () => {
      vigente = false;
    };
  }, []);

  const personas = useMemo(
    () => filtrarPersonas(respuesta?.personas ?? [], filtros),
    [respuesta, filtros]
  );
  const persona = respuesta?.personas.find((p) => p.dni === elegida) ?? null;

  const guardar = async (archivos: ExcelLeido[], mensajes: string[] = []) => {
    if (archivos.length > 0) {
      const resultados = await guardarRendiciones({ archivos });
      const guardados = resultados.filter((r) => r.resultado === 'GUARDADO');
      if (guardados.length > 0) {
        mensajes.push(`${cantidad(guardados.length, 'Excel guardado', 'Excel guardados')}.`);
        setDesactualizado(true);
      }
      for (const r of resultados.filter((x) => x.resultado === 'REPETIDO')) {
        mensajes.push(`"${r.archivo}" ya estaba cargado como "${r.existentes.join(', ')}".`);
      }
      setADefinir((prev) => [
        ...prev.filter((p) => !archivos.some((a) => a.archivo === p.excel.archivo)),
        ...resultados.flatMap((resultado, i) =>
          resultado.resultado === 'A_DEFINIR' ? [{ excel: archivos[i], resultado }] : []
        ),
      ]);
      await recargarLista();
    }
    setAvisos(mensajes);
  };

  const ejecutar = async (que: 'archivos' | 'cuentas' | 'exportar', accion: () => Promise<void>, falla: string) => {
    setTarea(que);
    setError(null);
    try {
      await accion();
    } catch (err) {
      setError(mensajeError(err, falla));
    } finally {
      setTarea(null);
    }
  };

  const agregarArchivos = (event: React.ChangeEvent<HTMLInputElement>, deCarpeta: boolean) => {
    const input = event.target;
    const elegidos = Array.from(input.files ?? []);
    if (elegidos.length === 0) return;
    void ejecutar(
      'archivos',
      async () => {
        const archivos = deCarpeta ? elegidos.filter((f) => esExcelDeCarpeta(f.name)) : elegidos;
        const mensajes: string[] = archivos.length === 0 ? ['La carpeta no tiene archivos .xlsx.'] : [];
        const leidos: ExcelLeido[] = [];
        for (const file of archivos) {
          const { lote, error: motivo } = await leerArchivoRendicionCatalinas(file).catch(() => ({
            lote: null,
            error: `No se pudo leer "${file.name}". Verifique que no esté dañado ni con clave.`,
          }));
          if (lote) leidos.push({ archivo: lote.archivo, filas: lote.filas });
          else mensajes.push(motivo ?? `No se pudo leer "${file.name}".`);
        }
        input.value = '';
        await guardar(leidos, mensajes);
      },
      'No se pudieron guardar los Excel.'
    );
  };

  const actualizar = () =>
    ejecutar(
      'cuentas',
      async () => {
        setRespuesta(await calcularCuentaCorriente());
        setDesactualizado(false);
      },
      'No se pudieron armar las cuentas.'
    );

  const quitar = (r: RendicionResumen) => {
    if (!window.confirm(`¿Quitar "${r.archivo}"? Sus filas dejan de contarse en las cuentas.`)) return;
    void ejecutar(
      'archivos',
      async () => {
        await quitarRendicion(r.id);
        setDesactualizado(true);
        await recargarLista();
      },
      'No se pudo quitar el Excel.'
    );
  };

  const exportar = () =>
    ejecutar(
      'exportar',
      async () => {
        const ExcelJS = (await import('exceljs')).default;
        const libro = new ExcelJS.Workbook();
        for (const tabla of construirTablasCuenta(personas)) {
          if (tabla.filas.length > 0) agregarTablaExcel(libro, tabla.titulo, tabla);
        }
        await descargarLibroExcel(libro, `cuentas_huarpes_${new Date().toLocaleDateString('sv-SE')}.xlsx`);
      },
      'No se pudo generar el Excel.'
    );

  const elegir = (dni: string) => {
    setElegida(dni);
    setVerTodo(false);
    requestAnimationFrame(() => detalleRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  };

  const cambiarFiltros = (cambio: Partial<FiltrosCuenta>) => setFiltros((prev) => ({ ...prev, ...cambio }));

  return (
    <>
      <form
        className="reportes-filtros"
        onSubmit={(e) => {
          e.preventDefault();
          if (!ocupado) void actualizar();
        }}
      >
        {selectorReporte}
        <div className="flex flex-col gap-1.5 text-xs font-semibold text-slate-700">
          Excel de Huarpes
          <div className="flex gap-2">
            <button type="button" className={BOTON} disabled={ocupado} onClick={() => inputArchivosRef.current?.click()}>
              Agregar archivos
            </button>
            <button
              type="button"
              className={BOTON}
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
            onChange={(e) => agregarArchivos(e, false)}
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
            onChange={(e) => agregarArchivos(e, true)}
          />
        </div>
        <button type="submit" className="reportes-primario" disabled={ocupado || rendiciones.length === 0}>
          {tarea === 'cuentas' ? 'Consultando Oracle...' : 'Actualizar cuentas'}
        </button>
      </form>

      {error && <div className="reportes-error">{error}</div>}
      {avisos.length > 0 && (
        <div className="reportes-advertencia">
          {avisos.map((a) => (
            <div key={a}>{a}</div>
          ))}
        </div>
      )}
      {aDefinir.map(({ excel, resultado }) => (
        <div key={excel.archivo} className="reportes-advertencia flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          <span>
            <strong>{resultado.periodo}</strong> ya tiene cargado "{resultado.existentes.join(', ')}". ¿Qué hago
            con "{excel.archivo}"?
          </span>
          {(['REEMPLAZAR', 'SUMAR'] as const).map((opcion) => (
            <button
              key={opcion}
              type="button"
              className={ENLACE}
              disabled={ocupado}
              onClick={() =>
                void ejecutar(
                  'archivos',
                  () => guardar([{ ...excel, si_existe: opcion }]),
                  'No se pudo guardar el Excel.'
                )
              }
            >
              {opcion === 'REEMPLAZAR' ? 'Es la versión corregida: reemplazar' : 'Trae otras filas: sumarlo'}
            </button>
          ))}
          <button
            type="button"
            className={ENLACE}
            onClick={() => setADefinir((prev) => prev.filter((p) => p.excel.archivo !== excel.archivo))}
          >
            No cargarlo
          </button>
        </div>
      ))}
      {respuesta && desactualizado && (
        <div className="reportes-advertencia">
          Cambió la lista de Excel. Presione <strong>Actualizar cuentas</strong> para volver a acomodar todo.
        </div>
      )}

      {rendiciones.length > 0 && (
        <details className="reportes-resultado mb-5" open={!respuesta}>
          <summary className="cursor-pointer px-5 py-3 text-sm text-slate-700">
            <strong>{cantidad(rendiciones.length, 'Excel guardado', 'Excel guardados')}</strong> ·{' '}
            {rendiciones[0].periodo} a {rendiciones[rendiciones.length - 1].periodo} ·{' '}
            {formatPesos(rendiciones.reduce((suma, r) => suma + r.importe, 0))}
          </summary>
          <div className="reportes-tabla !max-h-[320px]" tabIndex={0} aria-label="Excel guardados">
            <table>
              <thead>
                <tr>
                  <th>Mes</th>
                  <th>Archivo</th>
                  <th className="reportes-numerico">Filas</th>
                  <th className="reportes-numerico">Total</th>
                  <th>Cargado</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {rendiciones.map((r) => (
                  <tr key={r.id}>
                    <td>{r.periodo}</td>
                    <td>{r.archivo}</td>
                    <td className="reportes-numerico">{r.cantidad_filas.toLocaleString('es-AR')}</td>
                    <td className="reportes-numerico">{formatPesos(r.importe)}</td>
                    <td>
                      {new Date(`${r.creado_en}Z`).toLocaleDateString('es-AR')} · {r.usuario}
                    </td>
                    <td className="text-right">
                      <button
                        type="button"
                        className="cursor-pointer border-0 bg-transparent text-xs text-red-700 underline"
                        aria-label={`Quitar ${r.archivo}`}
                        disabled={ocupado}
                        onClick={() => quitar(r)}
                      >
                        Quitar
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}

      {!ocupado && rendiciones.length === 0 && !error && (
        <div className="reportes-vacio">
          Agregue los Excel de Huarpes. Quedan guardados, así que la próxima vez sólo hay que sumar el nuevo.
        </div>
      )}
      {tarea === 'archivos' && <div className="reportes-vacio">Guardando los Excel...</div>}
      {tarea === 'cuentas' && (
        <div className="reportes-vacio">Armando las cuentas con los pagos de Oracle. Puede tardar medio minuto.</div>
      )}

      {respuesta && tarea !== 'cuentas' && (
        <>
          <div className="reportes-resumen">
            {GRUPOS_CUENTA.map((g) => {
              const suyos = respuesta.resumen.filter((r) => g.estados.includes(r.estado));
              const activo = filtros.grupo === g.id;
              return (
                <button
                  key={g.id}
                  type="button"
                  aria-pressed={activo}
                  title={g.ayuda}
                  className={`flex cursor-pointer flex-col gap-2 rounded-xl border bg-white p-5 text-left ${
                    activo ? 'border-blue-600 ring-1 ring-blue-600' : 'border-slate-200 hover:border-slate-400'
                  }`}
                  onClick={() => cambiarFiltros({ grupo: activo ? 'todos' : g.id, estado: 'todos' })}
                >
                  <span>{g.titulo}</span>
                  <strong>
                    {cantidad(suyos.reduce((n, r) => n + r.personas, 0), 'persona', 'personas')}
                  </strong>
                  <span>{g.ayuda}</span>
                </button>
              );
            })}
          </div>

          {respuesta.meses_sin_excel.length > 0 && (
            <div className="reportes-advertencia">
              Sin Excel cargado: <strong>{respuesta.meses_sin_excel.join(', ')}</strong>. El cobro mensual de esos
              meses queda aparte, en espera: no se usa para dar por pagada una fila de otro mes.
            </div>
          )}

          <div className="reportes-resultado">
            <div className="reportes-barra">
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Filtrar estado"
                  value={filtros.estado}
                  onChange={(e) =>
                    cambiarFiltros({ grupo: 'todos', estado: e.target.value as FiltrosCuenta['estado'] })
                  }
                >
                  <option value="todos">Todos los estados</option>
                  {(Object.keys(TITULO_ESTADO) as EstadoCuenta[]).map((e) => (
                    <option key={e} value={e}>
                      {TITULO_ESTADO[e]}
                    </option>
                  ))}
                </select>
                <input
                  type="search"
                  aria-label="Buscar"
                  placeholder="Persona, DNI, préstamo o lote"
                  value={filtros.busqueda}
                  onChange={(e) => cambiarFiltros({ busqueda: e.target.value })}
                />
              </div>
              <div className="flex items-center gap-3">
                <span className="text-xs text-slate-600" aria-live="polite">
                  {personas.length} de {cantidad(respuesta.personas.length, 'persona', 'personas')}
                </span>
                <button
                  type="button"
                  className={BOTON}
                  title="Las personas filtradas, sus filas a mirar y los pagos sin fila"
                  disabled={ocupado || personas.length === 0}
                  onClick={() => void exportar()}
                >
                  {tarea === 'exportar' ? 'Exportando...' : 'Excel'}
                </button>
              </div>
            </div>
            <div className="reportes-tabla !max-h-[460px]" tabIndex={0} aria-label="Cuentas por persona">
              <table>
                <thead>
                  <tr>
                    <th>Persona</th>
                    <th>DNI</th>
                    <th>Estado</th>
                    <th className="reportes-numerico">Rendido</th>
                    <th className="reportes-numerico">Aplicado</th>
                    <th className="reportes-numerico" title="Rendido menos aplicado">
                      Diferencia
                    </th>
                    <th className="reportes-numerico" title="Lo que entraría en cuotas impagas">
                      Para imputar
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {personas.map((p) => (
                    <tr key={p.dni} className={p.dni === elegida ? '!bg-blue-50' : undefined}>
                      <td>
                        <button type="button" className={`${ENLACE} text-left`} onClick={() => elegir(p.dni)}>
                          {p.nombre || 'Sin nombre'}
                        </button>
                      </td>
                      <td>{p.dni}</td>
                      <td>
                        <span className={BADGE[p.estado]}>{TITULO_ESTADO[p.estado]}</span>
                      </td>
                      <td className="reportes-numerico">{formatPesos(p.rendido)}</td>
                      <td className="reportes-numerico">{formatPesos(p.aplicado)}</td>
                      <td className="reportes-numerico">
                        {Math.abs(p.diferencia) < 0.005 ? '-' : formatPesos(p.diferencia)}
                      </td>
                      <td className="reportes-numerico">{p.propuesto > 0 ? formatPesos(p.propuesto) : '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div ref={detalleRef} className="scroll-mt-4">
            {persona && (
              <DetalleCuenta persona={persona} verTodo={verTodo} alCambiarVista={() => setVerTodo((v) => !v)} />
            )}
          </div>
        </>
      )}
    </>
  );
}

function DetalleCuenta({
  persona,
  verTodo,
  alCambiarVista,
}: {
  persona: PersonaCuenta;
  verTodo: boolean;
  alCambiarVista: () => void;
}) {
  const filas = verTodo ? persona.filas : persona.filas.filter(filaParaMirar);
  const cuotas = verTodo ? persona.cuotas : persona.cuotas.filter(cuotaParaMirar);
  return (
    <section className="reportes-resultado mt-5" aria-label={`Cuenta de ${persona.nombre}`}>
      <div className="reportes-barra">
        <div>
          <h3>{persona.nombre}</h3>
          <div className="text-sm text-slate-700">
            Rendido {formatPesos(persona.rendido)} · Aplicado {formatPesos(persona.aplicado)}
            {persona.espera_excel > 0 && ` · En espera de su Excel ${formatPesos(persona.espera_excel)}`}
          </div>
        </div>
        <button type="button" className={BOTON} aria-pressed={verTodo} onClick={alCambiarVista}>
          {verTodo ? 'Ver sólo lo que no encaja' : 'Ver la cuenta completa'}
        </button>
      </div>
      {persona.avisos.length > 0 && (
        <div className="reportes-advertencia mx-5 mt-4">
          {persona.avisos.map((a) => (
            <div key={a}>{a}</div>
          ))}
        </div>
      )}

      <h4 className="mx-5 mt-5 mb-2 text-sm font-semibold text-slate-800">Lo que rindió Huarpes</h4>
      {filas.length === 0 ? (
        <p className="mx-5 text-sm text-slate-600">Todas sus filas tienen el pago que corresponde.</p>
      ) : (
        <div className="reportes-tabla !max-h-[420px]" tabIndex={0} aria-label="Filas rendidas">
          <table>
            <thead>
              <tr>
                <th>Mes</th>
                <th className="reportes-numerico">Importe</th>
                <th>Situación</th>
                <th>Detalle</th>
                <th>Excel</th>
              </tr>
            </thead>
            <tbody>
              {filas.map((f) => (
                <tr key={`${f.archivo}|${f.fila_excel}`}>
                  <td>{f.fecha.slice(0, 7)}</td>
                  <td className="reportes-numerico">{formatPesos(f.importe)}</td>
                  <td>{etiquetaFila(f)}</td>
                  <td className="!whitespace-normal">
                    <div className="w-[480px] text-xs">{f.detalle}</div>
                  </td>
                  <td>
                    <div className="max-w-[240px] truncate" title={f.archivo}>
                      {f.archivo}
                    </div>
                    <div className="text-xs text-slate-500">Fila {f.fila_excel}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h4 className="mx-5 mt-5 mb-2 text-sm font-semibold text-slate-800">Cuotas y pagos en Oracle</h4>
      {cuotas.length === 0 ? (
        <p className="mx-5 mb-5 text-sm text-slate-600">
          No tiene cuotas impagas ni pagos sin fila en el período de los Excel.
        </p>
      ) : (
        <div className="reportes-tabla !max-h-[420px]" tabIndex={0} aria-label="Cuotas y pagos">
          <table>
            <thead>
              <tr>
                <th>Préstamo</th>
                <th>Cuota</th>
                <th className="reportes-numerico">Importe</th>
                <th className="reportes-numerico">Saldo</th>
                <th className="reportes-numerico">Entraría</th>
                <th>Pagos</th>
              </tr>
            </thead>
            <tbody>
              {cuotas.map((c) => (
                <tr key={`${c.idprestamo}|${c.haber_cuota}`}>
                  <td>#{c.idprestamo}</td>
                  <td>{formatearHaber(c.haber_cuota)}</td>
                  <td className="reportes-numerico">{formatPesos(c.importe)}</td>
                  <td className="reportes-numerico">{c.saldo > 0 ? formatPesos(c.saldo) : '-'}</td>
                  <td className="reportes-numerico">{c.propuesto > 0 ? formatPesos(c.propuesto) : '-'}</td>
                  <td className="!whitespace-normal">
                    {c.pagos.length === 0 && '-'}
                    {c.pagos.map((p) => (
                      <div key={`${p.idcobro}|${p.idcobroreg}`} className="w-[520px] text-xs">
                        {formatPesos(p.importe)} · lote #{p.idcobro}, registro {p.idcobroreg} · haber{' '}
                        {formatearHaber(p.haber_lote)}
                        {p.detalle && (
                          <span className={p.situacion === 'SIN_FILA' ? 'text-[#92400e]' : 'text-slate-500'}>
                            {' '}
                            · {p.detalle}
                          </span>
                        )}
                      </div>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h4 className="mx-5 mt-5 mb-2 text-sm font-semibold text-slate-800">Mes por mes</h4>
      <div className="reportes-tabla !max-h-[360px]" tabIndex={0} aria-label="Mes por mes">
        <table>
          <thead>
            <tr>
              <th>Haber</th>
              <th className="reportes-numerico">Rendido</th>
              <th className="reportes-numerico">Aplicado</th>
              <th className="reportes-numerico">Diferencia</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {persona.meses.map((m) => (
              <tr key={m.mes}>
                <td>{m.mes}</td>
                <td className="reportes-numerico">{m.rendido > 0 ? formatPesos(m.rendido) : '-'}</td>
                <td className="reportes-numerico">{m.aplicado > 0 ? formatPesos(m.aplicado) : '-'}</td>
                <td className="reportes-numerico">
                  {Math.abs(m.rendido - m.aplicado) < 0.005 ? '-' : formatPesos(m.rendido - m.aplicado)}
                </td>
                <td>{m.sin_excel ? 'Sin Excel cargado' : ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
