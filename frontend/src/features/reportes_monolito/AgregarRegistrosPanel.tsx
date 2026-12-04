import { useMemo, useRef, useState } from 'react';
import { buscarPersonas } from '../../services/api/personasApi';
import type { Persona } from '../../types/persona';
import { AgregarPorFechaAltaCard } from './AgregarPorFechaAltaCard';
import { parsearExcelIdPersonas } from './filtrosMasivosApi';
import type { BancoFiltroMasivo } from './filtrosMasivosApi';

interface RegistroPendiente {
  id_persona: number;
  etiqueta?: string;
}

interface Props {
  bancoDestino: BancoFiltroMasivo;
  baseIds: Set<number>;
  descripcionSugerida: string;
  subiendo: boolean;
  onConfirmarSubida: (idsAgregar: number[], descripcion: string) => Promise<void>;
}

export function AgregarRegistrosPanel({
  bancoDestino,
  baseIds,
  descripcionSugerida,
  subiendo,
  onConfirmarSubida,
}: Props) {
  const [pendientes, setPendientes] = useState<Map<number, RegistroPendiente>>(new Map());
  const [descripcion, setDescripcion] = useState(descripcionSugerida);
  const [ultimaSugerida, setUltimaSugerida] = useState(descripcionSugerida);

  // Estado Excel
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [leyendoExcel, setLeyendoExcel] = useState(false);
  const [infoExcel, setInfoExcel] = useState<string | null>(null);
  const [errorLocal, setErrorLocal] = useState<string | null>(null);

  // Estado carga manual (buscador + pegado directo)
  const [queryPersona, setQueryPersona] = useState('');
  const [buscandoPersona, setBuscandoPersona] = useState(false);
  const [resultadosPersona, setResultadosPersona] = useState<Persona[]>([]);
  const [idsPegados, setIdsPegados] = useState('');

  if (descripcionSugerida !== ultimaSugerida) {
    setUltimaSugerida(descripcionSugerida);
    setDescripcion(descripcionSugerida);
  }

  const agregarAlStaging = (items: RegistroPendiente[]) => {
    setPendientes((prev) => {
      const next = new Map(prev);
      for (const item of items) {
        if (!next.has(item.id_persona)) {
          next.set(item.id_persona, item);
        }
      }
      return next;
    });
  };

  const quitarDelStaging = (idPersona: number) => {
    setPendientes((prev) => {
      const next = new Map(prev);
      next.delete(idPersona);
      return next;
    });
  };

  const handleSubirExcel = async (file: File | undefined) => {
    if (!file) return;
    setLeyendoExcel(true);
    setErrorLocal(null);
    setInfoExcel(null);
    try {
      const res = await parsearExcelIdPersonas(file);
      agregarAlStaging(res.id_personas_unicos.map((id) => ({ id_persona: id })));
      const notas = [
        `${file.name}: ${res.id_personas_unicos.length} IdPersona únicos cargados`,
      ];
      if (res.duplicados_en_archivo > 0) {
        notas.push(`${res.duplicados_en_archivo} repetidos en el archivo`);
      }
      if (res.filas_invalidas.length > 0) {
        notas.push(`${res.filas_invalidas.length} filas inválidas omitidas`);
      }
      setInfoExcel(notas.join(' · '));
    } catch (err) {
      setErrorLocal(err instanceof Error ? err.message : 'No se pudo leer el archivo Excel.');
    } finally {
      setLeyendoExcel(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleBuscarPersona = async (e: React.FormEvent) => {
    e.preventDefault();
    const termino = queryPersona.trim();
    if (!termino) return;
    setBuscandoPersona(true);
    setErrorLocal(null);
    try {
      const esNumero = /^\d+$/.test(termino);
      const params = esNumero
        ? termino.length >= 7
          ? { documento: termino }
          : { id_persona: Number(termino) }
        : { nombre_apellido: termino };
      const encontrados = await buscarPersonas(params);
      setResultadosPersona(encontrados.slice(0, 15));
      if (encontrados.length === 0) {
        setErrorLocal('No se encontraron personas con ese criterio.');
      }
    } catch (err) {
      setErrorLocal(err instanceof Error ? err.message : 'Error al buscar personas.');
    } finally {
      setBuscandoPersona(false);
    }
  };

  const handleAgregarPegados = () => {
    setErrorLocal(null);
    const tokens = idsPegados
      .split(/[\s,;]+/)
      .map((t) => t.trim())
      .filter(Boolean);
    if (tokens.length === 0) return;

    const validos: RegistroPendiente[] = [];
    const invalidos: string[] = [];
    for (const tok of tokens) {
      if (/^\d+$/.test(tok) && Number(tok) > 0) {
        validos.push({ id_persona: Number(tok) });
      } else {
        invalidos.push(tok);
      }
    }
    if (validos.length > 0) {
      agregarAlStaging(validos);
      setIdsPegados('');
    }
    if (invalidos.length > 0) {
      setErrorLocal(`Valores ignorados (no son IdPersona numéricos): ${invalidos.slice(0, 8).join(', ')}`);
    }
  };

  const resumenUnion = useMemo(() => {
    const lista = Array.from(pendientes.values());
    let nuevos = 0;
    let yaEnBase = 0;
    for (const item of lista) {
      if (baseIds.has(item.id_persona)) yaEnBase += 1;
      else nuevos += 1;
    }
    return {
      stagingTotal: lista.length,
      nuevos,
      yaEnBase,
      totalFinal: baseIds.size + nuevos,
      lista,
    };
  }, [pendientes, baseIds]);

  const handleConfirmar = async () => {
    if (resumenUnion.stagingTotal === 0) return;
    setErrorLocal(null);
    await onConfirmarSubida(
      resumenUnion.lista.map((x) => x.id_persona),
      descripcion.trim()
    );
    setPendientes(new Map());
    setInfoExcel(null);
    setResultadosPersona([]);
  };

  return (
    <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
      <h3 className="m-0 mb-1 text-base font-bold text-slate-900">
        Agregar personas a la lista
      </h3>
      <p className="m-0 mb-4 text-xs text-slate-500">
        Cargá un Excel con columna <strong>IdPersona</strong> y/o sumá personas manualmente. Al
        confirmar se unirá con la lista base (sin duplicados) y se subirá la lista completa como tu
        nueva versión vigente en <strong>{bancoDestino}</strong>.
      </p>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Bloque 1: Carga por Excel */}
        <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4">
          <div className="mb-2 text-sm font-semibold text-slate-800">
            1. Agregar desde Excel (.xlsx / .csv)
          </div>
          <p className="m-0 mb-3 text-xs text-slate-500">
            Requiere únicamente una columna con encabezado <code>IdPersona</code> en la primera fila.
          </p>
          <input
            ref={fileInputRef}
            type="file"
            accept=".xlsx,.csv"
            disabled={leyendoExcel || subiendo}
            onChange={(e) => void handleSubirExcel(e.target.files?.[0])}
            className="block w-full cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs text-slate-700 file:mr-3 file:cursor-pointer file:rounded-md file:border-0 file:bg-blue-50 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-blue-700 hover:file:bg-blue-100"
          />
          {leyendoExcel && (
            <div className="mt-2 text-xs font-medium text-blue-700">Leyendo archivo...</div>
          )}
          {infoExcel && (
            <div className="mt-2 rounded-md border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs text-emerald-800">
              {infoExcel}
            </div>
          )}
        </div>

        {/* Bloque 2: Carga manual */}
        <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-4">
          <div className="mb-2 text-sm font-semibold text-slate-800">
            2. Carga manual (buscador o pegado de IdPersona)
          </div>
          <form onSubmit={(e) => void handleBuscarPersona(e)} className="mb-2.5 flex gap-2">
            <input
              type="text"
              value={queryPersona}
              onChange={(e) => setQueryPersona(e.target.value)}
              placeholder="DNI, Apellido/Nombre o IdPersona..."
              className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-800"
            />
            <button
              type="submit"
              disabled={buscandoPersona || !queryPersona.trim()}
              className="cursor-pointer rounded-lg bg-slate-800 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-900 disabled:opacity-50"
            >
              {buscandoPersona ? '...' : 'Buscar'}
            </button>
          </form>

          {resultadosPersona.length > 0 && (
            <div className="mb-2.5 max-h-40 overflow-y-auto rounded-md border border-slate-200 bg-white">
              {resultadosPersona.map((p) => {
                const pid = p.idPersona;
                const yaAgregado = pendientes.has(pid) || baseIds.has(pid);
                return (
                  <div
                    key={pid}
                    className="flex items-center justify-between border-b border-slate-100 px-2.5 py-1.5 text-xs last:border-b-0"
                  >
                    <div>
                      <span className="font-mono font-semibold text-slate-700">#{pid}</span>{' '}
                      <span className="font-medium text-slate-900">
                        {p.apellido}, {p.nombre}
                      </span>{' '}
                      <span className="text-slate-500">DNI {p.numeroDoc}</span>
                    </div>
                    <button
                      type="button"
                      disabled={yaAgregado}
                      onClick={() =>
                        agregarAlStaging([
                          {
                            id_persona: pid,
                            etiqueta: `${p.apellido}, ${p.nombre}`,
                          },
                        ])
                      }
                      className="cursor-pointer rounded bg-blue-600 px-2 py-0.5 text-[11px] font-semibold text-white hover:bg-blue-700 disabled:bg-slate-200 disabled:text-slate-500"
                    >
                      {baseIds.has(pid) ? 'En base' : pendientes.has(pid) ? 'Agregado' : '+ Agregar'}
                    </button>
                  </div>
                );
              })}
            </div>
          )}

          <div className="flex gap-2">
            <input
              type="text"
              value={idsPegados}
              onChange={(e) => setIdsPegados(e.target.value)}
              placeholder="O pegá IdPersona separados por coma o espacio..."
              className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-800"
            />
            <button
              type="button"
              disabled={!idsPegados.trim()}
              onClick={handleAgregarPegados}
              className="cursor-pointer rounded-lg border border-blue-600 bg-white px-3 py-1.5 text-xs font-semibold text-blue-700 hover:bg-blue-50 disabled:opacity-40"
            >
              + Sumar IDs
            </button>
          </div>
        </div>
      </div>

      {errorLocal && (
        <div className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
          {errorLocal}
        </div>
      )}

      {/* Bloque 3: Agregar por fecha de alta */}
      <AgregarPorFechaAltaCard
        baseIds={baseIds}
        deshabilitado={subiendo}
        onSumarPersonas={agregarAlStaging}
      />

      {/* Bandeja de pendientes + preview de unión */}
      <div className="mt-4 rounded-lg border border-blue-100 bg-blue-50/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-700">
            <span>
              Base: <strong className="text-slate-900">{baseIds.size.toLocaleString('es-AR')}</strong>
            </span>
            <span>+</span>
            <span>
              Nuevos reales:{' '}
              <strong className="text-emerald-700">
                {resumenUnion.nuevos.toLocaleString('es-AR')}
              </strong>
            </span>
            {resumenUnion.yaEnBase > 0 && (
              <span className="text-amber-700">
                ({resumenUnion.yaEnBase.toLocaleString('es-AR')} ya estaban en base)
              </span>
            )}
            <span>=</span>
            <span className="rounded-md bg-blue-100 px-2 py-0.5 font-semibold text-blue-900">
              Total final: {resumenUnion.totalFinal.toLocaleString('es-AR')}
            </span>
          </div>

          {resumenUnion.stagingTotal > 0 && (
            <button
              type="button"
              onClick={() => {
                setPendientes(new Map());
                setInfoExcel(null);
              }}
              className="cursor-pointer text-xs font-medium text-slate-500 underline hover:text-slate-800"
            >
              Limpiar bandeja ({resumenUnion.stagingTotal})
            </button>
          )}
        </div>

        {resumenUnion.stagingTotal > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {resumenUnion.lista.slice(0, 25).map((item) => {
              const yaExiste = baseIds.has(item.id_persona);
              return (
                <span
                  key={item.id_persona}
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                    yaExiste
                      ? 'bg-amber-100 text-amber-800'
                      : 'bg-white text-slate-800 ring-1 ring-slate-200'
                  }`}
                >
                  #{item.id_persona}
                  {item.etiqueta ? ` · ${item.etiqueta}` : ''}
                  {yaExiste ? ' (ya está)' : ''}
                  <button
                    type="button"
                    onClick={() => quitarDelStaging(item.id_persona)}
                    className="ml-0.5 cursor-pointer text-slate-400 hover:text-red-600"
                    aria-label={`Quitar ${item.id_persona}`}
                  >
                    ×
                  </button>
                </span>
              );
            })}
            {resumenUnion.stagingTotal > 25 && (
              <span className="self-center text-xs text-slate-500">
                ... y {(resumenUnion.stagingTotal - 25).toLocaleString('es-AR')} más
              </span>
            )}
          </div>
        )}

        <div className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="flex-1">
            <label
              htmlFor="descripcion-filtro-masivo"
              className="mb-1 block text-xs font-semibold text-slate-700"
            >
              Descripción de la nueva versión (opcional, máx. 200 caracteres)
            </label>
            <input
              id="descripcion-filtro-masivo"
              type="text"
              maxLength={200}
              value={descripcion}
              onChange={(e) => setDescripcion(e.target.value)}
              placeholder="Ej: Cuotas sociales + altas diciembre..."
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"
            />
          </div>

          <button
            type="button"
            disabled={resumenUnion.stagingTotal === 0 || subiendo}
            onClick={() => void handleConfirmar()}
            className="cursor-pointer rounded-lg bg-emerald-600 px-5 py-2 text-sm font-bold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {subiendo
              ? 'Subiendo al monolito...'
              : `Unir y subir a ${bancoDestino} (${resumenUnion.totalFinal.toLocaleString('es-AR')})`}
          </button>
        </div>
      </div>
    </div>
  );
}
