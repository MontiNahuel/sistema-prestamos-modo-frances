import assert from 'node:assert/strict';
import test from 'node:test';
import { readFileSync } from 'node:fs';
import { BANCOS_IMPUTACION, ESTADOS_IMPUTACION, enGrupos, fechaBanco, fechaHora, filtrarRegistros, formularioImputacion, mesHaber, nombreDescarga, sePuedeImputar, textoConfirmacion, textoConfirmacionCobros } from '../src/features/imputaciones/imputaciones.ts';
import { describirMovimiento } from '../src/components/personas/cuentaCorrienteHelpers.ts';
import { TIPOS_REPORTE } from '../src/features/reportes/reportes.ts';

test('Imputación tiene su propio botón y no figura como un reporte más', () => {
  const leer = ruta => readFileSync(new URL(`../src/${ruta}`, import.meta.url), 'utf8');
  assert.match(leer('components/common/Navbar.tsx'), /key: 'imputacion', label: 'Imputación'/);
  assert.match(leer('App.tsx'), /currentTab === 'imputacion' && <ImputacionPanel/);
  assert.equal(TIPOS_REPORTE.some(t => /imputaci/i.test(t.titulo)), false);
  assert.deepEqual(Object.values(BANCOS_IMPUTACION).map(b => b.nombre), ['ICBC']);
});

test('las fechas del banco no se desplazan', () => {
  assert.equal(fechaBanco('20261218'), '18/12/2026');
  assert.equal(fechaBanco(''), '—');
});

test('el envío lleva el archivo y sólo los datos indicados', () => {
  const archivo = new File(['x'], 'r.txt');
  assert.deepEqual([...formularioImputacion(archivo).keys()], ['archivo']);
  const form = formularioImputacion(archivo, { lista: 11029, huella: 'abc' });
  assert.equal(form.get('lista'), '11029');
  assert.equal(form.get('huella'), 'abc');
  assert.equal(nombreDescarga(11029), 'RESPUESTA_11029.txt');
  assert.match(nombreDescarga(), /\.zip$/);
});

const PRUEBA = { produccion: false, sitio: 'test.ejemplo', base: 'Beta' };
const LISTA = { numero: 11029, numero_banco: 11029, recibidos: 14, cobrados: 3, cobrado_centavos: 2175000, rechazados: 11, sin_respuesta: [] };

test('la confirmación muestra destino, lista, cantidades e importe', () => {
  const texto = textoConfirmacion(LISTA, PRUEBA);
  for (const parte of ['11029', 'prueba (test.ejemplo · Beta)', 'Registros: 14', 'Cobrados: 3', '21.750,00', 'Rechazados: 11']) assert.ok(texto.includes(parte), parte);
  assert.doesNotMatch(texto, /sin respuesta|se corrige/i);
  assert.match(textoConfirmacion(LISTA, { ...PRUEBA, produccion: true }), /PRODUCCIÓN/);
  assert.equal(Object.keys(ESTADOS_IMPUTACION).length, 5);
});

test('la confirmación avisa si se corrige el número o se completan faltantes', () => {
  const lista = { ...LISTA, numero: 11020, numero_banco: 11019, sin_respuesta: [{ cbu_valido: false }, { cbu_valido: true }] };
  const texto = textoConfirmacion(lista, PRUEBA, true);
  assert.match(texto, /número 11019: se corrige a 11020/);
  assert.match(texto, /Sin respuesta del banco: 2\. Se completan como no procesados \(NP\)/);
  assert.match(texto, /ATENCIÓN: 1 de ellos con CBU válido/);
  assert.doesNotMatch(textoConfirmacion({ ...LISTA, sin_respuesta: [{ cbu_valido: false }] }, PRUEBA, true), /ATENCIÓN/);
  assert.match(textoConfirmacion(lista, PRUEBA), /Sin respuesta del banco: 2\. No se envían/);
  assert.doesNotMatch(textoConfirmacion(lista, PRUEBA), /NP|ATENCIÓN/);
  assert.equal(formularioImputacion(new File(['x'], 'r.txt'), { completar: false }).get('completar'), 'false');
});

test('sólo se ofrecen para imputar las completas y las incompletas', () => {
  assert.deepEqual(Object.keys(ESTADOS_IMPUTACION).filter(estado => sePuedeImputar({ estado })), ['LISTA', 'INCOMPLETA']);
});

test('los cobros manuales se confirman con total y repetidos, y viajan en tandas', () => {
  const cobros = [{ importe_centavos: 550000, repetido_con: '' }, { importe_centavos: 550000, repetido_con: '131203 (11/11)' }];
  const texto = textoConfirmacionCobros(cobros, PRUEBA);
  for (const parte of ['2 cobros manuales', '11.000,00', '1 también']) assert.ok(texto.includes(parte), parte);
  assert.deepEqual(enGrupos([1, 2, 3, 4, 5], 2), [[1, 2], [3, 4], [5]]);
  assert.deepEqual(formularioImputacion(new File(['x'], 'r.txt'), { claves: ['a', 'b'], base: 'Beta' }).getAll('claves'), ['a', 'b']);
});

test('los registros se filtran por resultado y por cualquier dato, sin importar los acentos', () => {
  const fila = (referencia, resultado, nombre, id_persona = 1) => ({ referencia, resultado, nombre, id_persona, id_persona_banco: 9, documento: '111', cbu: '222' });
  const filas = [fila('A', 'OK', 'PÉREZ, Ana'), fila('B', 'R10', 'PEREZ, Luis'), fila('C', '', 'GÓMEZ, Eva', null)];
  const ver = (grupo, buscar) => filtrarRegistros(filas, grupo, buscar).map(f => f.referencia).join('');
  assert.deepEqual([ver('', ''), ver('COBRADO', ''), ver('RECHAZADO', ''), ver('SIN_RESPUESTA', '')], ['ABC', 'A', 'B', 'C']);
  assert.deepEqual([ver('', 'perez'), ver('', 'ana pérez'), ver('RECHAZADO', 'ana'), ver('', '222')], ['AB', 'A', '', 'ABC']);
});

test('los movimientos de CoopYa muestran banco, haber y respuesta', () => {
  const desglose = [{ idMovimiento: 7, periodoObligacion: '2026-11-01T00:00:00' }, { idMovimiento: 8, periodoObligacion: '2026-10-01T00:00:00' }];
  assert.deepEqual(describirMovimiento({ id: 7, concepto: '', banco: 'ICBC', tipoImporte: 'CuotaSocial', resultado: 'R10', resultadoDescripcion: 'Falta de fondos' }, desglose),
    { haber: '2026-11', banco: 'ICBC', concepto: 'CUOTA_SOCIAL', respuesta: 'R10 · Falta de fondos' });
  assert.equal(describirMovimiento({ id: 7, concepto: '', banco: 'ICBC', resultado: 'NP', resultadoDescripcion: 'Código no reconocido: NP' }, []).respuesta, 'NP · No procesado: el banco no lo respondió');
  assert.deepEqual(describirMovimiento({ id: 'local', concepto: 'Préstamo', origen: 'SISTEMA_FRANCES', explicacion: 'Pago' }, desglose),
    { haber: '—', banco: 'SISTEMA_FRANCES', concepto: 'Préstamo', respuesta: 'Pago' });
});

test('haberes y horarios se muestran en el formato y la hora de Argentina', () => {
  assert.equal(mesHaber('2026-10'), '10/2026');
  assert.equal(mesHaber(null), '—');
  assert.match(fechaHora('2026-12-28T02:30:00Z'), /^27\/12\/26/);
});
