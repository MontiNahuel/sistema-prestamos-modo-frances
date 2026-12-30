import test from 'node:test';
import assert from 'node:assert/strict';
import {
  FILTROS_CUENTA_INICIALES,
  GRUPOS_CUENTA,
  TITULO_ESTADO,
  construirTablasCuenta,
  cuotaParaMirar,
  etiquetaFila,
  filaParaMirar,
  filtrarPersonas,
} from '../src/features/reportes_extra/cuentaCorrienteHuarpes.ts';

const fila = (cambios) => ({
  archivo: 'mayo.xlsx', fila_excel: 1, fecha: '2026-05-31', importe: 100.5,
  situacion: 'PAGADA', certeza: 'MISMO_MES', propuesta: null, detalle: 'd', ...cambios,
});
const pago = (cambios) => ({
  idcobro: 900, idcobroreg: 7, haber_lote: '202605', recibido: '2026-06-10', importe: 100.5,
  situacion: 'CON_FILA', detalle: '', ...cambios,
});
const cuota = (cambios) => ({
  idprestamo: 5000, haber_cuota: '202604', importe: 100.5, saldo: 0, pagos: [pago()], propuesto: 0, ...cambios,
});
const persona = (cambios) => ({
  dni: '20000001', nombre: 'PERSONA UNO', estado: 'CIERRA', rendido: 100.5, aplicado: 100.5, diferencia: 0,
  espera_excel: 0, propuesto: 0, avisos: [], meses: [], filas: [fila()], cuotas: [cuota()], ...cambios,
});

test('cada estado de cuenta cae en una sola tarjeta', () => {
  const estados = GRUPOS_CUENTA.flatMap((g) => g.estados);
  assert.deepEqual([...estados].sort(), Object.keys(TITULO_ESTADO).sort());
  assert.equal(new Set(estados).size, estados.length);
});

test('filtra por tarjeta, estado, persona, préstamo y lote', () => {
  const personas = [
    persona({}),
    persona({ dni: '20000002', nombre: 'PERSONA DOS', estado: 'REVISAR', cuotas: [cuota({ idprestamo: 6000, pagos: [pago({ idcobro: 901 })] })] }),
  ];
  const con = (cambios) => filtrarPersonas(personas, { ...FILTROS_CUENTA_INICIALES, ...cambios }).map((p) => p.dni);
  assert.equal(con({}).length, 2);
  assert.deepEqual(con({ grupo: 'PAGOS_SIN_EXPLICAR' }), ['20000002']);
  assert.deepEqual(con({ estado: 'CIERRA' }), ['20000001']);
  assert.deepEqual(con({ busqueda: ' dos ' }), ['20000002']);
  assert.deepEqual(con({ busqueda: '6000' }), ['20000002']);
  assert.deepEqual(con({ busqueda: '901' }), ['20000002']);
});

test('sólo se muestra para mirar lo que no encajó', () => {
  assert.equal(filaParaMirar(fila({})), false);
  assert.equal(filaParaMirar(fila({ certeza: 'ANTERIOR' })), true);
  assert.equal(filaParaMirar(fila({ situacion: 'SIN_CUOTA', certeza: null })), true);
  assert.equal(etiquetaFila(fila({ situacion: 'PROPUESTA', propuesta: 'PARCIAL' })), 'Pago parcial');
  assert.equal(etiquetaFila(fila({ certeza: 'TIPEO' })), 'Pagada con otro importe');
  assert.equal(cuotaParaMirar(cuota({})), false);
  assert.equal(cuotaParaMirar(cuota({ saldo: 10 })), true);
  assert.equal(cuotaParaMirar(cuota({ importe: 90 })), true); // pagada de más
  assert.equal(cuotaParaMirar(cuota({ pagos: [pago({ situacion: 'SIN_FILA' })] })), true);
});

test('el Excel de revisión lleva el lote y el registro de cada pago sin fila', () => {
  const [personas, filas, pagos] = construirTablasCuenta([
    persona({
      estado: 'REVISAR',
      filas: [fila({}), fila({ fila_excel: 2, situacion: 'SIN_CUOTA', certeza: null })],
      cuotas: [cuota({ pagos: [pago({}), pago({ idcobroreg: 8, situacion: 'SIN_FILA', detalle: 'sin fila' })] })],
    }),
  ]);
  assert.equal(personas.filas[0].rendido, 10050);
  assert.deepEqual(filas.filas.map((f) => f.fila), [2]);
  assert.deepEqual(
    pagos.filas.map((p) => [p.idcobro, p.idcobroreg, p.idprestamo, p.cuota, p.importe]),
    [['900', '8', '5000', '2026-04', 10050]]
  );
});
