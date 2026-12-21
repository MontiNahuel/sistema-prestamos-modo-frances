import test from 'node:test';
import assert from 'node:assert/strict';
import ExcelJS from 'exceljs';
import { construirReporte, fechaArgentina } from '../src/features/reportes/reportes.ts';
import { crearLibroReporte } from '../src/features/reportes/exportarReporte.ts';
import { cargarCartera, cargarCuotasSocialesPeriodo } from '../src/features/reportes/reportesApi.ts';

const filtros = (tipo, otros = {}) => ({ tipo, desde: '2026-10-01', hasta: '2026-10-31', buscar: '', numeroPrestamo: '', estadoPrestamo: '', estadoCuota: '', ...otros });
const cuota = (numero, otros = {}) => ({ id: `c${numero}`, numero_cuota: numero, fecha_vencimiento: `2026-10-${String(numero * 10).padStart(2, '0')}`, capital_centavos: 10000, interes_centavos: 1000, iva_interes_centavos: 210, cuota_total_centavos: 11210, estado: 'PENDIENTE', monto_pagado_centavos: 0, fecha_pago: null, ...otros });
const prestamo = (otros = {}) => ({ id: 'prestamo-1', numero_prestamo: 237, persona_id: 42, persona_nombre: 'Asociado de prueba', persona_doc: '001234', fecha_alta: '2026-10-01T12:00:00', monto_solicitado_centavos: 20000, total_capital_centavos: 20000, plazo_meses: 2, tna_pactada: '0.6', total_a_pagar_centavos: 22420, saldo_deudor_actual_centavos: 20000, estado: 'ACTIVO', cuotas: [cuota(1), cuota(2)], ...otros });
const generar = (tipo, cartera = [prestamo()], otros = {}) => construirReporte(cartera, filtros(tipo, otros), '2026-10-23');

test('fechas: vencimientos sin desfase y datetimes UTC convertidos a Buenos Aires', () => {
  assert.equal(fechaArgentina('2026-10-01'), '2026-10-01');
  assert.equal(fechaArgentina('2026-10-01T02:30:00'), '2026-09-30');
  assert.equal(fechaArgentina('2026-11-01T02:59:59Z'), '2026-10-31');
});

test('caída: límites inclusivos, vencidas, pagadas, cancelados y totales exactos', () => {
  const p = prestamo({ cuotas: [cuota(1, { fecha_vencimiento: '2026-10-01', estado: 'PAGADA', monto_pagado_centavos: 11210 }), cuota(2, { fecha_vencimiento: '2026-10-31', monto_pagado_centavos: 100 })] });
  const r = generar('caida', [p]);
  assert.equal(r.filas.length, 2);
  assert.deepEqual(r.filas.map(f => f.estado), ['PAGADA', 'PENDIENTE']);
  assert.equal(r.resumen[1].valor, 22420);
  assert.equal(r.resumen[2].valor, 11110);
  assert.equal(generar('caida', [prestamo({ estado: 'CANCELADO' })]).resumen[2].valor, 0);
  assert.equal(generar('caida', [prestamo()], { estadoCuota: 'VENCIDA' }).filas.length, 2);
  assert.equal(generar('caida', [prestamo({ cuotas: [cuota(1, { fecha_vencimiento: null })] })]).filas.length, 0);
});

test('último pago usa solo el registro más reciente, conserva sin pagos y cuenta vencidas', () => {
  const p = prestamo({ saldo_deudor_actual_centavos: 10000, cuotas: [cuota(1, { estado: 'PAGADA', monto_pagado_centavos: 11210, fecha_pago: '2026-10-10T14:00:00' }), cuota(2)] });
  const r = generar('ultimo-pago', [p, prestamo({ id: 'sin-pago' })]);
  assert.equal(r.filas[0].importe, 11210);
  assert.equal(r.filas[0].ultimoPago, '2026-10-10');
  assert.equal(r.filas[0].pendientes, 1);
  assert.equal(r.filas[0].vencidas, 1);
  assert.equal(r.filas[1].ultimoPago, null);
  assert.equal(r.resumen[1].valor, 1);
  assert.equal(generar('ultimo-pago', [p], { desde: '2026-10-11' }).filas.length, 0);
});

test('último pago no suma pagos anteriores del mismo día', () => {
  const p = prestamo({ cuotas: [cuota(1, { estado: 'PAGADA', monto_pagado_centavos: 11210, fecha_pago: '2026-10-10T14:00:00' }), cuota(2, { estado: 'PAGADA', monto_pagado_centavos: 11210, fecha_pago: '2026-10-10T15:00:00' })] });
  assert.equal(generar('ultimo-pago', [p]).filas[0].importe, 11210);
});

test('vencimientos ausentes se advierten y no se interpretan como cero cuotas vencidas', () => {
  const p = prestamo({ cuotas: [cuota(1, { fecha_vencimiento: null }), cuota(2)] });
  assert.match(generar('caida', [p]).advertencias[0], /1 cuotas sin fecha/);
  const r = generar('ultimo-pago', [p]);
  assert.equal(r.filas[0].vencidas, null);
  assert.equal(r.advertencias.length, 1);
});

test('otorgados: fecha local de alta, tasas decimales y gastos no disponibles', () => {
  const r = generar('otorgados', [prestamo(), prestamo({ id: 'septiembre', fecha_alta: '2026-10-01T02:59:59' })]);
  assert.equal(r.filas.length, 1);
  assert.equal(r.filas[0].tasa, .6);
  assert.equal(r.filas[0].gastos, null);
  assert.equal(r.filas[0].primeraCuota, 11210);
});

test('cobranzas: capital, intereses e IVA concilian y saldo respeta orden real de pagos', () => {
  const p = prestamo({ saldo_deudor_actual_centavos: 0, cuotas: [cuota(1, { estado: 'PAGADA', monto_pagado_centavos: 11210, fecha_pago: '2026-10-15T14:00:00' }), cuota(2, { estado: 'PAGADA', monto_pagado_centavos: 11210, fecha_pago: '2026-10-05T14:00:00' })] });
  const r = generar('cobranzas', [p]);
  assert.equal(r.filas[0].cuota, 2);
  assert.equal(r.filas[0].saldo, 10000);
  assert.equal(r.filas[1].saldo, 0);
  assert.equal(r.filas[0].tipoPago, 'Cuota anticipada');
  assert.equal(r.filas[0].medio, null);
  for (const f of r.filas) assert.equal(f.capital + f.interes + f.iva + f.otros, f.importe);
  assert.equal(r.resumen[1].valor, 22420);
});

test('cobranzas parciales o saldos no conciliados no fabrican imputaciones', () => {
  const p = prestamo({ cuotas: [cuota(1, { monto_pagado_centavos: 3000, fecha_pago: '2026-10-05T12:00:00' }), cuota(2)] });
  const r = generar('cobranzas', [p]);
  assert.equal(r.filas[0].importe, null);
  assert.equal(r.filas[0].capital, null);
  assert.equal(r.filas[0].saldo, null);
  assert.equal(r.resumen[1].valor, 0);
  assert.equal(generar('ultimo-pago', [p]).filas[0].importe, null);
});

test('cobranzas: abonos de meses distintos conservan importe, fecha, banco y saldo en el Excel', async () => {
  const primerAbono = { fecha_cobro: '2026-09-25', banco: 'BAPRO', cobrado_centavos: 4000,
    capital_centavos: 3500, interes_centavos: 400, iva_centavos: 100, costo_operativo_centavos: 0, saldo_cuota_centavos: 7210 };
  const segundoAbono = { fecha_cobro: '2026-10-05', banco: 'NACION', cobrado_centavos: 7210,
    capital_centavos: 6500, interes_centavos: 600, iva_centavos: 110, costo_operativo_centavos: 0, saldo_cuota_centavos: 0 };
  const p = prestamo({ persona_nombre: 'Pérez Ana', saldo_deudor_actual_centavos: 10000, cuotas: [
    cuota(1, { estado: 'PAGADA', monto_pagado_centavos: 11210, fecha_pago: '2026-10-05T03:00:00',
      cobros_bancarios: [segundoAbono, primerAbono] }),
    cuota(2),
  ] });
  const sep = filtros('cobranzas', { desde: '2026-09-01', hasta: '2026-09-30', buscar: 'ana perez' });
  const septiembre = construirReporte([p], sep, '2026-10-23');
  assert.equal(septiembre.resumen[1].valor, 4000);
  assert.deepEqual(septiembre.filas.map(f => [f.cobranza, f.medio, f.capital, f.saldo, f.tipoPago]),
    [['2026-09-25', 'BAPRO', 3500, 16500, 'Pago parcial']]);
  const octubre = generar('cobranzas', [p]);
  assert.deepEqual(octubre.filas.map(f => [f.importe, f.medio, f.saldo]), [[7210, 'NACION', 10000]]);
  const libro = await crearLibroReporte(septiembre, sep, '2026-10-23T15:00:00Z');
  const indiceImporte = septiembre.columnas.findIndex(c => c.key === 'importe') + 1;
  assert.equal(libro.getWorksheet('Detalle').getCell(2, indiceImporte).value, 40);

  const manual = { ...p, cobros_manuales: [{ cuota_numero: 1, fecha_registro: '2026-10-05T15:00:00', monto_centavos: 7210 }],
    cuotas: [{ ...p.cuotas[0], fecha_pago: '2026-10-05T15:00:00', cobros_bancarios: [primerAbono] }, p.cuotas[1]] };
  assert.deepEqual(generar('cobranzas', [manual]).filas.map(f => [f.importe, f.medio, f.capital, f.saldo]),
    [[7210, 'Manual', 6500, 10000]]);
  const sinAuditoria = generar('cobranzas', [{ ...manual, cobros_manuales: [] }]);
  assert.equal(sinAuditoria.filas[0].importe, null);
  assert.equal(sinAuditoria.resumen[1].valor, 0);
});

test('API de cobranzas: solicita el detalle y rechaza una respuesta que traiga solo acumulados', async t => {
  globalThis.localStorage = { getItem: () => null };
  let incluirDetalle = true;
  t.mock.method(globalThis, 'fetch', async url => {
    assert.match(String(url), /\/api\/v1\/prestamos\/cobranzas\?limit=500&offset=0$/);
    return Response.json([incluirDetalle
      ? prestamo({ cobros_manuales: [], cuotas: [cuota(1, { cobros_bancarios: [] }), cuota(2, { cobros_bancarios: [] })] })
      : prestamo()]);
  });
  const signal = new AbortController().signal;
  assert.equal((await cargarCartera(signal, () => {}, true)).length, 1);
  incluirDetalle = false;
  await assert.rejects(cargarCartera(signal, () => {}, true), /detalle de los cobros/);
});

test('búsqueda, estados, rangos inválidos y cartera vacía', () => {
  assert.equal(generar('caida', [prestamo()], { buscar: '001234' }).filas.length, 2);
  assert.equal(generar('caida', [prestamo()], { buscar: 'prestamo-1' }).filas.length, 2);
  assert.equal(generar('caida', [prestamo()], { buscar: '237' }).filas.length, 0);
  assert.equal(generar('caida', [prestamo()]).filas[0].numeroPrestamo, 237);
  assert.equal(generar('caida', [prestamo()], { numeroPrestamo: '237' }).filas.length, 2);
  assert.equal(generar('caida', [prestamo()], { numeroPrestamo: '23' }).filas.length, 0);
  const conUuidParecido = prestamo({ id: 'cd366237-9ed9-4891-9175-3309902eff59', numero_prestamo: 5, persona_id: 7, persona_doc: '999999' });
  assert.equal(generar('caida', [conUuidParecido], { buscar: '237' }).filas.length, 2);
  assert.equal(generar('caida', [conUuidParecido], { numeroPrestamo: '237' }).filas.length, 0);
  assert.equal(generar('caida', [conUuidParecido], { numeroPrestamo: '5' }).filas.length, 2);
  assert.equal(generar('otorgados', [prestamo()], { estadoPrestamo: 'MORA' }).filas.length, 0);
  assert.equal(generar('caida', []).resumen[2].valor, 0);
  assert.throws(() => generar('caida', [], { desde: '2026-11-01' }), /período válido/);
});

test('Excel real: roundtrip preserva números, centavos, fechas, documentos y textos sin fórmulas', async () => {
  const r = generar('otorgados', [prestamo({ persona_nombre: '=HYPERLINK("unsafe")' })]);
  const libro = await crearLibroReporte(r, filtros('otorgados'), '2026-10-23T15:00:00Z');
  const leido = new ExcelJS.Workbook();
  await leido.xlsx.load(await libro.xlsx.writeBuffer());
  assert.equal(leido.worksheets.length, 2);
  const hoja = leido.getWorksheet('Detalle');
  assert.equal(hoja.getCell('B2').value, '=HYPERLINK("unsafe")');
  assert.equal(hoja.getCell('C2').value, '001234');
  assert.equal(hoja.getCell('F2').value, 200);
  assert.equal(hoja.getCell('G2').value, .6);
  assert.equal(hoja.getCell('I2').value, 112.1);
  assert.equal(hoja.getCell('K2').value, 'No disponible');
  assert.ok(hoja.getCell('A2').value instanceof Date);
  assert.equal(hoja.getCell('A2').numFmt, 'dd/mm/yyyy');
  assert.ok(hoja.autoFilter);
  assert.equal(hoja.views[0].ySplit, 1);
});

test('otorgados unificado: historial completo, datos de línea, progreso y saldo se actualizan con la cartera', () => {
  const p = prestamo({ fecha_alta: '2026-09-01T12:00:00', linea_snapshot: { linea_nombre: 'Personal', motor_nombre: 'Francés' } });
  assert.equal(generar('otorgados', [p]).filas.length, 0);
  const r = generar('otorgados', [p], { todoPeriodo: true });
  assert.equal(r.filas.length, 1);
  assert.equal(r.filas[0].linea, 'Personal');
  assert.equal(r.filas[0].motor, 'Francés');
  assert.equal(r.filas[0].pagadas, 0);
  assert.equal(r.filas[0].pendientes, 2);
  assert.equal(r.resumen.at(-1).valor, 20000);
  const pagado = { ...p, saldo_deudor_actual_centavos: 10000, cuotas: [cuota(1, { estado: 'PAGADA', monto_pagado_centavos: 11210 }), cuota(2)] };
  const actualizado = generar('otorgados', [pagado], { todoPeriodo: true });
  assert.equal(actualizado.filas[0].pagadas, 1);
  assert.equal(actualizado.filas[0].pendientes, 1);
  assert.equal(actualizado.resumen.at(-1).valor, 10000);
  assert.equal(generar('otorgados', [{ ...p, estado: 'CANCELADO' }], { todoPeriodo: true, estadoPrestamo: 'ACTIVO' }).filas.length, 0);
  assert.equal(generar('otorgados', [p], { todoPeriodo: true, buscar: 'no-existe' }).filas.length, 0);
  assert.equal(generar('caida', [prestamo({ cuotas: [cuota(1, { fecha_vencimiento: '2026-09-01' })] })], { todoPeriodo: true }).filas.length, 0);
});

test('otorgados unificado: Excel conserva el alcance histórico y las nuevas columnas', async () => {
  const f = filtros('otorgados', { todoPeriodo: true });
  const r = construirReporte([prestamo({ fecha_alta: '2026-09-01T12:00:00', linea_snapshot: { linea_nombre: 'Personal', motor_nombre: 'Francés' } })], f);
  const libro = await crearLibroReporte(r, f, '2026-10-26T15:00:00Z');
  assert.equal(libro.getWorksheet('Resumen').getCell('B2').value, 'Todo el historial');
  const detalle = libro.getWorksheet('Detalle');
  const columnas = detalle.getRow(1).values;
  assert.equal(detalle.getRow(2).getCell(columnas.indexOf('Línea de préstamo')).value, 'Personal');
  assert.equal(detalle.getRow(2).getCell(columnas.indexOf('Cuotas pendientes')).value, 2);
});

test('condiciones: filtra otorgamientos y plazo, conserva cronograma completo y distingue TEA de TNA', () => {
  const p = prestamo({ plazo_meses: 6, tna_pactada: '0.795856326', tem_pactada: '0.05', alicuota_iva: '0.21', total_interes_centavos: 2000, total_iva_centavos: 420,
    linea_snapshot: { reglas_motor_json: { convencion_tasa: 'TEA_COMPUESTA' } },
    cuotas: [cuota(2, { fecha_vencimiento: '2027-01-10' }), cuota(1)] });
  const r = generar('condiciones', [p, prestamo({ id: 'otro-plazo', plazo_meses: 12 }), prestamo({ id: 'fuera', fecha_alta: '2026-09-01', plazo_meses: 6 })], { plazo: '6' });
  assert.equal(r.filas.length, 1);
  assert.ok(Math.abs(r.filas[0].tna - .6) < 1e-12);
  assert.equal(r.filas[0].tasa, .795856326);
  assert.equal(r.filas[0].intereses, 2000);
  assert.equal(r.filas[0].iva, 420);
  assert.equal(r.filas[0].gastos, null);
  assert.equal(r.filas[0].cft, null);
  assert.equal(r.resumen[1].valor, 20000);
  assert.deepEqual(r.anexos[0].filas.map(f => f.cuota), [1, 2]);
  assert.equal(r.anexos[0].filas[1].vencimiento, '2027-01-10');
  assert.match(r.advertencias[0], /CFT/);
  assert.equal(generar('condiciones', [p], { plazo: '12' }).filas.length, 0);
});

test('condiciones: Excel incluye resumen, condiciones y desglose, con importes y tasas numéricos', async () => {
  const p = prestamo({ tem_pactada: '0.05', alicuota_iva: '.21', total_interes_centavos: 2000, total_iva_centavos: 420 });
  const reporte = generar('condiciones', [p]);
  const libro = await crearLibroReporte(reporte, filtros('condiciones'), '2026-10-26T12:00:00Z');
  const copia = new ExcelJS.Workbook();
  await copia.xlsx.load(await libro.xlsx.writeBuffer());
  assert.deepEqual(copia.worksheets.map(h => h.name), ['Resumen', 'Detalle', 'Desglose de cuotas']);
  const valor = (hoja, titulo) => {
    const columnas = hoja.getRow(1).values;
    return hoja.getRow(2).getCell(columnas.indexOf(titulo)).value;
  };
  assert.equal(valor(copia.getWorksheet('Detalle'), 'Capital solicitado'), 200);
  assert.equal(valor(copia.getWorksheet('Detalle'), 'TNA'), .6);
  assert.equal(valor(copia.getWorksheet('Detalle'), 'CFT'), 'No disponible');
  assert.equal(valor(copia.getWorksheet('Desglose de cuotas'), 'Intereses'), 10);
  assert.equal(valor(copia.getWorksheet('Desglose de cuotas'), 'IVA sobre intereses'), 2.1);
  assert.equal(copia.getWorksheet('Desglose de cuotas').rowCount, 3);
});

test('API: carga más de 500 préstamos sin truncar y rechaza páginas fallidas', async t => {
  globalThis.localStorage = { getItem: () => null };
  const lista = Array.from({ length: 501 }, (_, i) => prestamo({ id: `p-${i}` }));
  const offsets = [];
  t.mock.method(globalThis, 'fetch', async url => {
    const offset = Number(new URL(url, 'http://test').searchParams.get('offset'));
    offsets.push(offset);
    return Response.json(lista.slice(offset, offset + 500));
  });
  assert.equal((await cargarCartera(new AbortController().signal, () => {})).length, 501);
  assert.deepEqual(offsets, [0, 500]);
  globalThis.fetch = async () => new Response('Error', { status: 500 });
  await assert.rejects(cargarCartera(new AbortController().signal, () => {}), /500/);
});

test('API: cronograma faltante se recupera del detalle; incompleto impide totales parciales', async t => {
  globalThis.localStorage = { getItem: () => null };
  t.mock.method(globalThis, 'fetch', async url => Response.json(url.includes('?') ? [prestamo({ cuotas: null })] : prestamo()));
  assert.equal((await cargarCartera(new AbortController().signal, () => {}))[0].cuotas.length, 2);
  globalThis.fetch = async () => Response.json([prestamo({ cuotas: [] })]);
  await assert.rejects(cargarCartera(new AbortController().signal, () => {}), /cronograma incompleto/);
});

test('caída: filtra primera cuota, última cuota o una cuota elegida según el plazo de cada préstamo', async () => {
  const corto = prestamo({
    id: 'p-corto',
    plazo_meses: 2,
    cuotas: [
      cuota(1, { fecha_vencimiento: '2026-10-05', cuota_total_centavos: 10000 }),
      cuota(2, { fecha_vencimiento: '2026-10-20', cuota_total_centavos: 15000 })
    ]
  });
  const largo = prestamo({
    id: 'p-largo',
    numero_prestamo: 238,
    plazo_meses: 3,
    cuotas: [
      cuota(1, { fecha_vencimiento: '2026-10-06', cuota_total_centavos: 20000 }),
      cuota(2, { fecha_vencimiento: '2026-10-15', cuota_total_centavos: 21000 }),
      cuota(3, { fecha_vencimiento: '2026-10-25', cuota_total_centavos: 22000 })
    ]
  });

  const primera = generar('caida', [corto, largo], { filtroCuota: 'primera' });
  assert.deepEqual(primera.filas.map(f => [f.prestamo, f.cuota]), [['p-corto', 1], ['p-largo', 1]]);
  assert.equal(primera.resumen[1].valor, 30000);

  const ultima = generar('caida', [corto, largo], { filtroCuota: 'ultima' });
  assert.deepEqual(ultima.filas.map(f => [f.prestamo, f.cuota]), [['p-corto', 2], ['p-largo', 3]]);
  assert.equal(ultima.resumen[1].valor, 37000);

  const elegida = generar('caida', [corto, largo], { filtroCuota: 'especifica', numeroCuota: '3' });
  assert.deepEqual(elegida.filas.map(f => [f.prestamo, f.cuota]), [['p-largo', 3]]);
  assert.equal(elegida.resumen[1].valor, 22000);

  assert.throws(() => generar('caida', [corto], { filtroCuota: 'especifica', numeroCuota: '' }), /número de cuota válido/);

  const libro = await crearLibroReporte(
    ultima,
    filtros('caida', { filtroCuota: 'ultima' }),
    '2026-10-26T12:00:00Z'
  );
  const resumen = libro.getWorksheet('Resumen');
  const filasResumen = [];
  resumen.eachRow(row => filasResumen.push([row.getCell(1).value, row.getCell(2).value]));
  assert.ok(filasResumen.some(([k, v]) => k === 'Cuota filtrada' && v === 'Última cuota'));
});

test('caída: soporta concepto Cuota Social y Préstamo y Cuota Social sin proyectar meses futuros', async t => {
  const csNov = {
    id: 'cs-1',
    socio_id: 42,
    persona_nombre: 'Asociado de prueba',
    persona_doc: '001234',
    prestamo_id: 'prestamo-1',
    numero_prestamo: 237,
    periodo: '2026-10',
    fecha_vencimiento: '2026-10-15',
    valor_centavos: 550000,
    monto_pagado_centavos: 0,
    estado: 'PENDIENTE',
    fecha_pago: null,
    cuota_social_activa: true,
  };
  const csPagada = {
    id: 'cs-2',
    socio_id: 43,
    persona_nombre: 'Socio Pagado',
    persona_doc: '30999888',
    prestamo_id: null,
    numero_prestamo: null,
    periodo: '2026-10',
    fecha_vencimiento: '2026-10-10',
    valor_centavos: 550000,
    monto_pagado_centavos: 550000,
    estado: 'PAGADA',
    fecha_pago: '2026-10-10T10:00:00',
    cuota_social_activa: true,
  };
  const csAnulada = {
    ...csPagada,
    id: 'cs-anulada',
    socio_id: 44,
    estado: 'ANULADA',
  };

  // Solo Cuota Social en el período vigente
  const soloCs = construirReporte(
    [],
    filtros('caida', { conceptoCaida: 'CUOTA_SOCIAL' }),
    '2026-10-23',
    [csNov, csPagada, csAnulada]
  );
  assert.equal(soloCs.filas.length, 2);
  assert.deepEqual(soloCs.filas.map(f => f.estado), ['PAGADA', 'VENCIDA']);
  assert.equal(soloCs.resumen[0].valor, 2);
  assert.equal(soloCs.resumen[1].valor, 1100000);
  assert.equal(soloCs.resumen[2].valor, 550000);
  assert.equal(soloCs.resumen[3].valor, 2);
  assert.equal(soloCs.advertencias.length, 0);

  // Período con fechas futuras advierte que no proyecta cuotas sociales a futuro
  const futuro = construirReporte(
    [prestamo({ cuotas: [cuota(1, { fecha_vencimiento: '2026-11-10' })] })],
    filtros('caida', {
      conceptoCaida: 'PRESTAMO_Y_CUOTA_SOCIAL',
      desde: '2026-10-01',
      hasta: '2026-12-31',
    }),
    '2026-10-23',
    [csNov, csPagada]
  );
  assert.equal(futuro.filas.length, 3);
  assert.equal(futuro.filas.filter(f => f.concepto === 'Cuota Social').length, 2);
  assert.equal(futuro.filas.filter(f => f.concepto === 'Préstamo').length, 1);
  assert.equal(futuro.resumen[3].valor, 1100000);
  assert.ok(futuro.advertencias.some(a => /no se proyectan a futuro/i.test(a)));

  const libro = await crearLibroReporte(
    futuro,
    filtros('caida', {
      conceptoCaida: 'PRESTAMO_Y_CUOTA_SOCIAL',
      desde: '2026-10-01',
      hasta: '2026-12-31',
    }),
    '2026-10-26T12:00:00Z'
  );
  const filasResumen = [];
  libro.getWorksheet('Resumen').eachRow(row => filasResumen.push([row.getCell(1).value, row.getCell(2).value]));
  assert.ok(filasResumen.some(([k, v]) => k === 'Concepto' && v === 'Préstamo y Cuota Social'));

  // API cargarCuotasSocialesPeriodo
  globalThis.localStorage = { getItem: () => null };
  t.mock.method(globalThis, 'fetch', async url => {
    assert.match(String(url), /\/api\/v1\/cuotas-sociales\/periodos\?desde=2026-10-01&hasta=2026-10-31$/);
    return Response.json([csNov]);
  });
  const cargadas = await cargarCuotasSocialesPeriodo('2026-10-01', '2026-10-31', new AbortController().signal);
  assert.equal(cargadas.length, 1);
});

// Personas inactivas: el Excel conserva todos los resultados de SQL.
test('personas inactivas: búsqueda, orden SQL y Excel completo con fechas y pesos', async () => {
  const { construirReportePersonasInactivas } = await import('../src/features/reportes/personasInactivas.ts');
  const personas = Array.from({length: 125}, (_, i) => ({
    Id: 125-i, NroSocio: 500+i, Apellido: 'Pruéba', Nombre: `Persona ${i}`,
    NumeroDoc: '00123456', Cuil: '20001234569', Estado: 2, EstadoNombre: 'Inactivo',
    FechaAlta: '2026-11-25T14:35:12', FechaBaja: null, Mail: 'persona@example.com',
    CapitalSocial: 125.37, Remuneracion: 12345.67, Observaciones: '=1+1', CampoNuevo: 'Dato SQL',
  }));
  const reporte = construirReportePersonasInactivas(personas, '');
  assert.equal(reporte.filas.length, 125);
  assert.equal(reporte.filas[0].Id, 125);
  assert.equal(reporte.filas[124].Id, 1);
  assert.equal(construirReportePersonasInactivas(personas, '00123456').filas.length, 125);
  assert.equal(construirReportePersonasInactivas(personas, ' NO EXISTE ').filas.length, 0);
  const filtrado = construirReportePersonasInactivas(personas, ' persona 124  PRUEBA ');
  assert.deepEqual(filtrado.filas.map(persona => persona.Id), [1]);
  const libroFiltrado = await crearLibroReporte(filtrado, { ...filtros('personas-inactivas'), buscar: 'persona 124 PRUEBA' }, '2026-11-25T18:00:00Z');
  assert.equal(libroFiltrado.getWorksheet('Detalle').rowCount, 2);
  const libro = await crearLibroReporte(reporte, filtros('personas-inactivas'), '2026-11-25T18:00:00Z');
  const reabierto = new ExcelJS.Workbook();
  await reabierto.xlsx.load(await libro.xlsx.writeBuffer());
  const detalle = reabierto.getWorksheet('Detalle');
  const indice = key => reporte.columnas.findIndex(c => c.key === key) + 1;
  assert.equal(detalle.rowCount, 126);
  assert.equal(detalle.getCell(2, indice('NumeroDoc')).value, '00123456');
  assert.equal(detalle.getCell(2, indice('CapitalSocial')).value, 125.37);
  assert.equal(detalle.getCell(2, indice('Remuneracion')).value, 12345.67);
  assert.equal(detalle.getCell(2, indice('FechaAlta')).value.toISOString(), '2026-11-25T14:35:12.000Z');
  assert.equal(detalle.getCell(2, indice('FechaAlta')).numFmt, 'dd/mm/yyyy hh:mm:ss');
  assert.equal(detalle.getCell(2, indice('FechaBaja')).value, 'No disponible');
  assert.equal(detalle.getCell(2, indice('Observaciones')).value, '=1+1');
  assert.equal(detalle.getCell(2, indice('CampoNuevo')).value, 'Dato SQL');
  const etiquetas = [];
  reabierto.getWorksheet('Resumen').eachRow(row => etiquetas.push(row.getCell(1).value));
  assert.ok(!etiquetas.includes('Estado préstamo'));
  assert.ok(!etiquetas.includes('Desde'));
});

test('personas inactivas: combina estado, fechas inclusivas y búsqueda al exportar', async () => {
  const {
    construirReportePersonasInactivas,
    FILTROS_PERSONAS_INACTIVAS_VACIOS: vacios,
    obtenerEstadosPersonasInactivas,
  } = await import('../src/features/reportes/personasInactivas.ts');
  const personas = [
    { Id: 4, Apellido: 'Pérez', Estado: 3, EstadoNombre: 'Baja', FechaAlta: '2026-11-10T23:59:59', FechaBaja: '2026-11-30T23:59:59' },
    { Id: 3, Apellido: 'Pérez', Estado: 3, EstadoNombre: 'Baja', FechaAlta: '2026-11-10T00:00:00', FechaBaja: null },
    { Id: 2, Apellido: 'Pérez', Estado: null, EstadoNombre: null, FechaAlta: '2026-11-09T23:59:59', FechaBaja: '2026-11-30T00:00:00' },
    { Id: 1, Apellido: 'López', Estado: 99, EstadoNombre: null, FechaAlta: null, FechaBaja: '2026-11-30T00:00:00' },
  ];
  assert.deepEqual(obtenerEstadosPersonasInactivas(personas), [['3', 'Baja'], ['99', 'Estado 99'], ['sin-estado', 'Sin estado asignado']]);
  const ids = (f) => construirReportePersonasInactivas(personas, '', { ...vacios, ...f }).filas.map(p => p.Id);
  assert.deepEqual(ids({}), [4, 3, 2, 1]);
  assert.deepEqual(ids({ estado: 'sin-estado' }), [2]);
  assert.deepEqual(ids({ altaDesde: '2026-11-10' }), [4, 3]);
  assert.deepEqual(ids({ altaHasta: '2026-11-09' }), [2]);
  assert.deepEqual(ids({ bajaDesde: '2026-11-30' }), [4, 2, 1]);
  assert.deepEqual(ids({ bajaHasta: '2026-11-30' }), [4, 2, 1]);
  assert.deepEqual(ids({ altaDesde: '2026-11-11', altaHasta: '2026-11-10' }), []);
  const reporte = construirReportePersonasInactivas(personas, 'perez', {
    estado: '3', altaDesde: '2026-11-10', altaHasta: '2026-11-10', bajaDesde: '2026-11-30', bajaHasta: '2026-11-30',
  });
  assert.deepEqual(reporte.filas.map(p => p.Id), [4]);
  const libro = await crearLibroReporte(reporte, { ...filtros('personas-inactivas'), buscar: 'perez' }, '2026-11-30T18:00:00Z');
  assert.equal(libro.getWorksheet('Detalle').rowCount, 2);
  assert.equal(libro.getWorksheet('Detalle').getCell('A2').value, 4);
  const resumen = libro.getWorksheet('Resumen').getColumn(2).values;
  assert.ok(resumen.some(v => String(v).includes('Estado seleccionado: Baja')));
  assert.ok(resumen.some(v => String(v).includes('Fecha de baja: desde 2026-11-30 hasta 2026-11-30')));
});
