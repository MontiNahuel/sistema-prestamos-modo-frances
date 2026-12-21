import type { CuotaSocialReporteItem } from '../../types/cuotaSocial';
import type { Prestamo } from '../../types/prestamo';
import { apiClient } from '../../services/api/client.ts';

/** Lee todas las páginas; nunca entrega un total parcial si falla una página o un detalle. */
export async function cargarCartera(signal: AbortSignal, progreso: (cantidad: number) => void, incluirCobranzas = false): Promise<Prestamo[]> {
  const prestamos: Prestamo[] = [];
  const vistos = new Set<string>();
  const limit = 500;
  const endpoint = incluirCobranzas ? '/api/v1/prestamos/cobranzas' : '/api/v1/prestamos';
  for (let offset = 0; ; offset += limit) {
    const pagina = await apiClient<Prestamo[]>(`${endpoint}?limit=${limit}&offset=${offset}`, { signal });
    if (!Array.isArray(pagina)) throw new Error('La API no devolvió un listado de préstamos válido.');
    for (const p of pagina) {
      if (incluirCobranzas && (!Array.isArray(p.cobros_manuales) || !Array.isArray(p.cuotas)
        || p.cuotas.some(c => !Array.isArray(c.cobros_bancarios)))) {
        throw new Error('La API no devolvió el detalle de los cobros por cuota.');
      }
      if (vistos.has(p.id)) throw new Error('La cartera cambió mientras se consultaba. Volvé a consultar para obtener totales completos.');
      vistos.add(p.id);
      prestamos.push(p);
    }
    progreso(prestamos.length);
    if (pagina.length < limit) break;
  }
  // Algunas versiones del listado no incluyen cuotas. Se recuperan con concurrencia limitada.
  let siguiente = 0;
  await Promise.all(Array.from({ length: Math.min(6, prestamos.length) }, async () => {
    while (siguiente < prestamos.length) {
      const i = siguiente++;
      if (!Array.isArray(prestamos[i].cuotas)) prestamos[i] = await apiClient<Prestamo>(`/api/v1/prestamos/${encodeURIComponent(prestamos[i].id)}`, { signal });
      if (!Array.isArray(prestamos[i].cuotas) || prestamos[i].cuotas!.length !== prestamos[i].plazo_meses) {
        throw new Error('Hay un préstamo con cronograma incompleto. No se generó el reporte para evitar totales parciales.');
      }
    }
  }));
  return prestamos;
}

/** Lista los períodos reales de Cuota Social entre desde y hasta (sin proyectar meses futuros). */
export async function cargarCuotasSocialesPeriodo(
  desde: string,
  hasta: string,
  signal: AbortSignal
): Promise<CuotaSocialReporteItem[]> {
  const qs = new URLSearchParams({ desde, hasta });
  const res = await apiClient<CuotaSocialReporteItem[]>(`/api/v1/cuotas-sociales/periodos?${qs.toString()}`, { signal });
  if (!Array.isArray(res)) throw new Error('La API no devolvió un listado de cuotas sociales válido.');
  return res;
}
