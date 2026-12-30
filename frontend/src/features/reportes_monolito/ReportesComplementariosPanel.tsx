import { useState } from 'react';
import '../reportes/reportes.css';
import { CuotasCoopyaView } from './CuotasCoopyaView';
import { ReportesMonolitoPanel } from './ReportesMonolitoPanel';

const VISTAS = { listas: 'Listas del Filtro Masivo', cuotas: 'Cuotas por haber' };
type Vista = keyof typeof VISTAS;

/** Reúne las listas del Filtro Masivo y los reportes sobre datos de CoopYa. */
export function ReportesComplementariosPanel() {
  const [vista, setVista] = useState<Vista>('listas');
  return (
    <>
      <div className="mb-5 flex flex-wrap gap-2" role="group" aria-label="Reportes complementarios">
        {(Object.keys(VISTAS) as Vista[]).map(v => (
          <button key={v} type="button" aria-pressed={vista === v} onClick={() => setVista(v)}
            className={`cursor-pointer rounded-md border border-solid px-4 py-2 text-sm font-semibold ${vista === v ? 'border-blue-600 bg-blue-600 text-white' : 'border-slate-300 bg-white text-slate-700'}`}>
            {VISTAS[v]}
          </button>
        ))}
      </div>
      {vista === 'listas' ? <ReportesMonolitoPanel /> : <CuotasCoopyaView />}
    </>
  );
}
