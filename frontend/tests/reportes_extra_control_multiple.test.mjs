import test from 'node:test';
import assert from 'node:assert/strict';
import ExcelJS from 'exceljs';
import { agregarTablaExcel } from '../src/features/reportes/exportarReporte.ts';
import { construirCsvImputacionCatalinas } from '../src/features/reportes_extra/catalinasControlSimple.ts';
import { parsearFilasRendicionCatalinas } from '../src/features/reportes_extra/catalinasExcelParser.ts';
import {
  FILTROS_MULTIPLE_INICIALES,
  armarRegistro,
  construirTablaGrupo,
  detectarRepetidasEntreArchivos,
  esExcelDeCarpeta,
  etiquetaEstadoMultiple,
  filasParaCsv,
  filtrarFilasMultiple,
  integrarLotes,
  nombreExportacion,
  relacionCuotaHaber,
  resumirAvisos,
} from '../src/features/reportes_extra/catalinasControlMultiple.ts';

function lote(archivo, filas) {
  return parsearFilasRendicionCatalinas(
    filas.map(([dni, importe, fecha]) => [dni, 'PERSONA PRUEBA', importe, fecha, 'CATALINAS']),
    archivo
  ).lote;
}

function fila(cambios) {
  return {
    archivo: 'a.xlsx', fila_excel: 1, fecha: '2026-06-30', dni: '20000001', nombre: 'PERSONA UNO',
    importe: 100.5, estado: 'NO_COBRADO', grupo: 'IMPUTABLE', posible_reenvio: false,
    cobrado_en_otro_periodo: false, subestado_flexible: 'IMPORTE_EXACTO', importe_cercano: 100.5,
    diferencia_importe: 0, diferencia_pct: 0, idcobro: 1, periodo_haber_lote: '202606',
    fecha_recepcion_lote: null, idprestamo: 1000, cuota_periodo: '2026-06', numero_cuota: null,
    haber_imputacion_csv: '202606', importe_imputacion_csv: 100.5, detalle_oracle: 'x', aviso: null, pago_a_confirmar: null,
    imputacion: null, ...cambios,
  };
}

const FILAS = [
  fila({}),
  fila({ fila_excel: 2, idprestamo: 1001, subestado_flexible: 'DENTRO_FLEXIBLE', haber_imputacion_csv: '202604', importe_imputacion_csv: 98 }),
  fila({ archivo: 'b.xlsx', idprestamo: 1002, dni: '20000002', haber_imputacion_csv: '202607' }),
  fila({ archivo: 'b.xlsx', fila_excel: 2, grupo: 'REVISAR', subestado_flexible: 'ATENCION', haber_imputacion_csv: null, importe_imputacion_csv: null }),
  fila({ archivo: 'b.xlsx', fila_excel: 3, grupo: 'COBRADO', estado: 'COBRADO', subestado_flexible: null, haber_imputacion_csv: null, importe_imputacion_csv: null }),
];

test('el CSV respeta los filtros y sólo lleva filas listas para imputar', () => {
  const todo = filasParaCsv(FILAS);
  assert.equal(todo.filas.length, 3);
  assert.equal(todo.importe, 299);
  assert.equal(
    construirCsvImputacionCatalinas(todo.filas),
    '68,1000,202606,100.50\r\n68,1001,202604,98.00\r\n68,1002,202607,100.50'
  );
  const con = (f) => filasParaCsv(filtrarFilasMultiple(FILAS, { ...FILTROS_MULTIPLE_INICIALES, ...f })).filas;
  assert.deepEqual(con({ archivo: 'b.xlsx' }).map((f) => f.idprestamo), [1002]);
  assert.deepEqual(con({ estado: 'DENTRO_FLEXIBLE' }).map((f) => f.idprestamo), [1001]);
  assert.deepEqual(con({ busqueda: '20000002' }).map((f) => f.idprestamo), [1002]);
  assert.equal(con({ grupo: 'REVISAR' }).length, 0);
  assert.equal(con({ grupo: 'COBRADO' }).length, 0);
});

test('una fila a revisar nunca entra al CSV aunque traiga cuota', () => {
  assert.equal(filasParaCsv([fila({ grupo: 'REVISAR' })]).filas.length, 0);
});

test('integrarLotes omite contenido idéntico y distingue archivos con el mismo nombre', () => {
  const a = lote('LIQ.xlsx', [['20000001', 10, '2026-06-30']]);
  const copia = lote('copia.xlsx', [['20000001', 10, '2026-06-30']]);
  const otro = lote('LIQ.xlsx', [['20000001', 11, '2026-07-31']]);
  const { lotes, avisos } = integrarLotes([a], [copia, otro]);
  assert.deepEqual(lotes.map((l) => l.archivo), ['LIQ.xlsx', 'LIQ.xlsx (2)']);
  assert.equal(lotes[1].filas[0].archivo, 'LIQ.xlsx (2)');
  assert.equal(avisos.length, 1);
});

test('avisa repetidas entre archivos, pero no dentro del mismo', () => {
  const a = lote('a.xlsx', [['20000001', 10, '2026-06-30'], ['20000001', 10, '2026-06-30']]);
  const b = lote('b.xlsx', [['20000001', 10, '2026-06-01'], ['20000002', 5, '2026-06-01']]);
  assert.equal(detectarRepetidasEntreArchivos([a]).filas, 0);
  assert.deepEqual(detectarRepetidasEntreArchivos([a, b]), { filas: 3, archivos: ['a.xlsx', 'b.xlsx'] });
});

test('de una carpeta toma sólo Excel reales', () => {
  assert.equal(esExcelDeCarpeta('LIQ.XLSX'), true);
  assert.equal(esExcelDeCarpeta('~$LIQ.xlsx'), false);
  assert.equal(esExcelDeCarpeta('imputacion_catalinas_07.csv'), false);
});

test('nombre de exportación y relación de la cuota con el haber', () => {
  const dia = new Date(2026, 11, 30);
  assert.equal(nombreExportacion('imp', [FILAS[0]], dia), 'imp_a');
  assert.equal(nombreExportacion('imp', FILAS, dia), 'imp_2_archivos_2026-12-30');
  assert.deepEqual(FILAS.map(relacionCuotaHaber), ['mismo mes', 'cuota anterior', 'cuota posterior', null, null]);
});

test('el Excel separa los grupos en hojas con importes numéricos', () => {
  const libro = new ExcelJS.Workbook();
  const tabla = construirTablaGrupo('IMPUTABLE', FILAS);
  agregarTablaExcel(libro, tabla.titulo, tabla);
  const hoja = libro.getWorksheet('Listo para imputar');
  assert.equal(hoja.rowCount, 4);
  const col = tabla.columnas.findIndex((c) => c.key === 'importe_imputacion_csv') + 1;
  assert.equal(hoja.getRow(3).getCell(col).value, 98);
  assert.equal(construirTablaGrupo('REVISAR', FILAS).filas.length, 1);
});

test('los avisos se cuentan y filtran sin cambiar qué entra al CSV', () => {
  const aviso = (cambios) => ({
    tipo: 'COMPLETA_CUOTA', texto: 'Junto con otra', idprestamo: 1, importe_cuota: 100,
    numero_grupo: 1, cuota_disponible: null, falta: 0, ...cambios,
  });
  const filas = [
    fila({ aviso: aviso({ tipo: 'RESTO_PENDIENTE', numero_grupo: null, falta: 500 }) }),
    fila({ fila_excel: 2, idprestamo: 1001 }),
    fila({ fila_excel: 3, grupo: 'REVISAR', aviso: aviso({ cuota_disponible: '202605' }) }),
    fila({ fila_excel: 4, grupo: 'REVISAR', aviso: aviso({ cuota_disponible: '202605' }) }),
    fila({ fila_excel: 5, grupo: 'REVISAR', aviso: aviso({ numero_grupo: 2 }) }),
    fila({ fila_excel: 6, grupo: 'COBRADO', aviso: aviso({ tipo: 'DIFERENCIA_REPETIDA', numero_grupo: null, falta: 9 }) }),
  ];
  assert.deepEqual(resumirAvisos(filas), {
    grupos: 2, gruposDisponibles: 1, pendientes: 1, faltaPendiente: 500, repetidas: 1,
  });
  const con = (a) => filtrarFilasMultiple(filas, { ...FILTROS_MULTIPLE_INICIALES, aviso: a });
  assert.deepEqual(con('COMPLETA_CUOTA').map((f) => f.fila_excel), [3, 4, 5]);
  assert.deepEqual(con('CUOTA_DISPONIBLE').map((f) => f.fila_excel), [3, 4]);
  assert.deepEqual(con('SIN_AVISO').map((f) => f.fila_excel), [2]);
  assert.equal(filasParaCsv(filas).filas.length, 2);
  assert.equal(filasParaCsv(con('SIN_AVISO')).filas.length, 1);
  assert.equal(construirTablaGrupo('IMPUTABLE', filas).filas[0].aviso, 'Resto pendiente: Junto con otra');
});

test('los pagos por confirmar y lo ya descargado no entran al CSV y se registran con sus datos', () => {
  const pago = {
    idcobro: 9, idcobroreg: 4, periodo_haber_lote: '202611', fecha_recepcion: '2026-12-30',
    idprestamo: 500, haber_cuota: '202401', importe: 98,
  };
  const enCsv = { operacion: 'op', origen: 'CSV', usuario: 'operadora', fecha: '2026-12-30T19:00:00', en_oracle: false };
  const sinCsv = { grupo: 'REVISAR', haber_imputacion_csv: null, importe_imputacion_csv: null };
  const filas = [
    fila({}),
    fila({ fila_excel: 2, ...sinCsv, pago_a_confirmar: pago }),
    fila({ fila_excel: 3, ...sinCsv, imputacion: enCsv }),
    fila({ fila_excel: 4, grupo: 'COBRADO', estado: 'COBRADO', imputacion: { ...enCsv, en_oracle: true } }),
  ];
  const con = (estado) => filtrarFilasMultiple(filas, { ...FILTROS_MULTIPLE_INICIALES, estado }).map((f) => f.fila_excel);
  assert.deepEqual(con('PAGO_A_CONFIRMAR'), [2]);
  assert.deepEqual(con('EN_CSV'), [3]);
  assert.deepEqual(filasParaCsv(filas).filas.map((f) => f.fila_excel), [1]);
  assert.deepEqual(filas.slice(1, 3).map(etiquetaEstadoMultiple), ['Pago por confirmar', 'En CSV, sin aplicar']);

  const csv = armarRegistro('CSV', filasParaCsv(filas).filas);
  assert.deepEqual(csv.filas, [{
    archivo: 'a.xlsx', fila_excel: 1, fecha: '2026-06-30', dni: '20000001', importe: 100.5,
    idprestamo: 1000, haber_cuota: '202606', importe_imputado: 100.5, idcobro: null, idcobroreg: null,
  }]);
  const confirmar = armarRegistro('CONFIRMADA', filas);
  assert.equal(confirmar.filas.length, 1);
  assert.deepEqual(
    [confirmar.filas[0].idcobro, confirmar.filas[0].idcobroreg, confirmar.filas[0].importe_imputado, confirmar.filas[0].haber_cuota],
    [9, 4, 98, '202401']
  );
});
