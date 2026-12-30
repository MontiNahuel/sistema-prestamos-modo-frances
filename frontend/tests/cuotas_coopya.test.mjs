import assert from 'node:assert/strict';
import test from 'node:test';
import {
  BANCOS, ESTADOS, SERVICIOS, filtrosIniciales, haberAnterior, nombreExcel, resumenSeleccion, validarFiltros,
} from '../src/features/reportes_monolito/cuotasCoopya.ts';

test('arranca con el haber del mes anterior y sin las cuotas que nunca se presentaron', () => {
  assert.equal(haberAnterior('2026-12-28'), '2026-11');
  assert.equal(haberAnterior('2027-01-05'), '2026-12');
  const f = filtrosIniciales('2026-12-28');
  assert.deepEqual([f.haber_desde, f.haber_hasta, f.servicios, f.bancos], ['2026-11', '2026-11', ['CUOTA_SOCIAL'], ['ICBC']]);
  assert.ok(!f.estados.includes('SIN_PRESENTAR') && !f.estados.includes('INACTIVA'));
  assert.equal(validarFiltros(f), '');
});

test('pide al menos una opción de cada filtro y un rango en orden', () => {
  const f = filtrosIniciales('2026-12-28');
  for (const campo of ['servicios', 'bancos', 'estados']) assert.match(validarFiltros({ ...f, [campo]: [] }), /al menos un/);
  assert.match(validarFiltros({ ...f, haber_desde: '2026-12' }), /anterior o igual/);
  assert.match(validarFiltros({ ...f, haber_hasta: '' }), /desde y hasta/);
});

test('sólo se pueden elegir Cuota Social e ICBC por ahora', () => {
  assert.deepEqual(SERVICIOS.filter(o => !o.proximamente).map(o => o.id), ['CUOTA_SOCIAL']);
  assert.deepEqual(BANCOS.filter(o => !o.proximamente).map(o => o.id), ['ICBC']);
});

test('resume lo elegido y nombra el Excel por haber', () => {
  assert.equal(resumenSeleccion(ESTADOS, []), 'Ninguno');
  assert.equal(resumenSeleccion(ESTADOS, ['RECHAZADO', 'COBRADO']), 'Cobrado, Rechazado');
  assert.equal(resumenSeleccion(ESTADOS, ['RECHAZADO', 'COBRADO', 'ESPERANDO']), '3 elegidos');
  const f = filtrosIniciales('2026-12-28');
  assert.equal(nombreExcel(f), 'cuota_social_haber_2026-11.xlsx');
  assert.equal(nombreExcel({ ...f, haber_desde: '2026-10' }), 'cuota_social_haber_2026-10_a_2026-11.xlsx');
});
