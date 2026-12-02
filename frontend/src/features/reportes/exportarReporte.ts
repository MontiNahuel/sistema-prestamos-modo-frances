import type { Workbook } from 'exceljs';
import { fechaArgentina } from './reportes.ts';
import type { FiltrosReporte, Reporte, TablaReporte } from './reportes';

export async function crearLibroReporte(reporte: Reporte, filtros: FiltrosReporte, generado: string) {
  const { default: ExcelJS } = await import('exceljs');
  const libro = new ExcelJS.Workbook();
  libro.creator = 'CoopYa Préstamos';
  libro.created = new Date(generado);
  const resumen = libro.addWorksheet('Resumen');
  resumen.columns = [{ width: 42 }, { width: 110 }];
  resumen.addRow([reporte.titulo]);
  const todoPeriodo = filtros.tipo === 'otorgados' && filtros.todoPeriodo === true;
  const esPersonas = filtros.tipo === 'padron' || filtros.tipo === 'personas-inactivas';
  const esProyeccion = filtros.tipo === 'proyeccion-cuota-social';
  if (esProyeccion) resumen.addRow(['Paquetes seleccionados', filtros.buscar]);
  else if (!esPersonas) {
  resumen.addRow(['Desde', todoPeriodo ? 'Todo el historial' : filtros.desde]);
  resumen.addRow(['Hasta', todoPeriodo ? 'Sin límite de fecha' : filtros.hasta]);
  resumen.addRow(['Búsqueda', filtros.buscar || 'Toda la cartera']);
  resumen.addRow(['N° préstamo', filtros.numeroPrestamo || 'Todos']);
  resumen.addRow(['Estado préstamo', filtros.estadoPrestamo || 'Todos']);
  resumen.addRow(['Estado cuota', filtros.estadoCuota || 'Todos']);
  if (filtros.tipo === 'caida') {
    const concepto =
      filtros.conceptoCaida === 'CUOTA_SOCIAL'
        ? 'Cuota Social'
        : filtros.conceptoCaida === 'PRESTAMO_Y_CUOTA_SOCIAL'
        ? 'Préstamo y Cuota Social'
        : 'Préstamo';
    resumen.addRow(['Concepto', concepto]);
    if (filtros.conceptoCaida !== 'CUOTA_SOCIAL') {
      const descCuota =
        filtros.filtroCuota === 'primera'
          ? 'Primera cuota'
          : filtros.filtroCuota === 'ultima'
          ? 'Última cuota'
          : filtros.filtroCuota === 'especifica'
          ? `Cuota N° ${filtros.numeroCuota || '-'}`
          : 'Todas';
      resumen.addRow(['Cuota filtrada', descCuota]);
    }
  }
  } else resumen.addRow(['Búsqueda', filtros.buscar || (filtros.tipo === 'personas-inactivas' ? 'Todas las personas inactivas' : 'Todos los socios')]);
  if (filtros.tipo === 'condiciones') resumen.addRow(['Plazo (meses)', filtros.plazo ? Number(filtros.plazo) : 'Todos']);
  resumen.addRow(['Generado (Buenos Aires)', new Date(generado).toLocaleString('es-AR', { timeZone: 'America/Argentina/Buenos_Aires' })]);
  const fuente =
    esProyeccion
      ? 'CoopYa SQL: dbo.Personas, dbo.TipoOrganismos y dbo.TipoPlanesCs.'
      : esPersonas
      ? 'CoopYa SQL: dbo.Personas y dbo.TipoEstados.'
      : filtros.tipo === 'caida' && filtros.conceptoCaida === 'CUOTA_SOCIAL'
      ? 'API /api/v1/cuotas-sociales/periodos (períodos reales sin proyección futura).'
      : filtros.tipo === 'caida' && filtros.conceptoCaida === 'PRESTAMO_Y_CUOTA_SOCIAL'
      ? 'API /api/v1/prestamos y /api/v1/cuotas-sociales/periodos.'
      : 'API /api/v1/prestamos y detalle de cuotas. Consulta completa paginada.';
  resumen.addRow(['Fuente', fuente]);
  resumen.addRow([]);
  for (const dato of reporte.resumen) {
    const fila = resumen.addRow([dato.titulo, dato.dinero ? dato.valor / 100 : dato.valor]);
    fila.getCell(2).numFmt = dato.dinero ? '"$" #,##0.00' : '#,##0';
  }
  resumen.addRow([]);
  for (const nota of reporte.notas) {
    const fila = resumen.addRow(['Criterio / disponibilidad', nota]);
    fila.getCell(2).alignment = { wrapText: true, vertical: 'top' };
    fila.height = Math.max(36, Math.ceil(nota.length / 100) * 16);
  }
  resumen.getRow(1).font = { bold: true, size: 16, color: { argb: 'FF1E3A8A' } };
  agregarTablaExcel(libro, 'Detalle', reporte);
  for (const anexo of reporte.anexos ?? []) agregarTablaExcel(libro, anexo.titulo, anexo);
  return libro;
}

export async function descargarReporte(reporte: Reporte, filtros: FiltrosReporte, generado: string) {
  const libro = await crearLibroReporte(reporte, filtros, generado);
  const sinPeriodo = filtros.tipo === 'proyeccion-cuota-social' || filtros.tipo === 'personas-inactivas';
  const periodo = sinPeriodo ? fechaArgentina(generado) : `${filtros.desde}-${filtros.hasta}`;
  await descargarLibroExcel(libro, `reporte-${filtros.tipo}-${periodo}.xlsx`);
}

/** Descarga un libro XLSX, compartido por reportes y simulaciones. */
export async function descargarLibroExcel(libro: Workbook, nombreArchivo: string) {
  const buffer = await libro.xlsx.writeBuffer();
  const blob = new Blob([new Uint8Array(buffer)], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
  const url = URL.createObjectURL(blob);
  const enlace = document.createElement('a');
  enlace.href = url;
  enlace.download = nombreArchivo;
  document.body.appendChild(enlace);
  enlace.click();
  enlace.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** Aplica a una tabla el formato de Excel compartido del sistema. */
export function agregarTablaExcel(libro: Workbook, nombre: string, tabla: TablaReporte) {
  const detalle = libro.addWorksheet(nombre, { views: [{ state: 'frozen', ySplit: 1 }] });
  detalle.columns = tabla.columnas.map(c => ({ header: c.titulo, key: c.key, width: c.key === 'prestamo' ? 40 : c.key === 'asociado' ? 32 : c.tipo === 'dinero' ? 24 : 27 }));
  for (const datos of tabla.filas) {
    const fila = detalle.addRow(tabla.columnas.map(c => {
      const valor = datos[c.key];
      if (valor === null || valor === undefined) return c.key === 'ultimoPago' ? 'Sin pagos registrados' : 'No disponible';
      if (c.tipo === 'dinero') return Number(valor) / 100;
      if (c.tipo === 'fecha-hora') return new Date(`${valor}Z`);
      if (c.tipo === 'fecha') return new Date(`${valor}T12:00:00Z`);
      return valor;
    }));
    tabla.columnas.forEach((c, i) => {
      const celda = fila.getCell(i + 1);
      if (typeof celda.value === 'number') celda.numFmt = c.tipo === 'dinero' || c.tipo === 'pesos' ? '"$" #,##0.00' : c.tipo === 'porcentaje' ? '0.00%' : '#,##0';
      if (c.tipo === 'fecha-hora' && celda.value instanceof Date) celda.numFmt = 'dd/mm/yyyy hh:mm:ss';
      if (c.tipo === 'fecha' && celda.value instanceof Date) celda.numFmt = 'dd/mm/yyyy';
      // Los textos se escriben como strings, nunca como fórmulas de Excel.
      celda.alignment = { vertical: 'middle' };
    });
  }
  detalle.getRow(1).height = 38;
  detalle.getRow(1).eachCell(celda => {
    celda.fill = { type: 'pattern', pattern: 'solid', fgColor: { argb: 'FF1E3A8A' } };
    celda.font = { bold: true, color: { argb: 'FFFFFFFF' } };
    celda.alignment = { wrapText: true, vertical: 'middle' };
  });
  detalle.autoFilter = { from: { row: 1, column: 1 }, to: { row: tabla.filas.length + 1, column: tabla.columnas.length } };
}
