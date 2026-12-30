import test from 'node:test';
import assert from 'node:assert/strict';
import ExcelJS from 'exceljs';
import {
  construirPayloadCartera,
  construirTablaExcelCarteraCuotas,
  construirTablaExcelCarteraPrestamos,
  etiquetaDiagnosticoCartera,
} from '../src/features/reportes_extra/catalinasCartera.ts';
import {
  normalizarFechaExcel,
  normalizarImporteExcel,
  parsearCsvRendicionCatalinas,
  parsearFilasRendicionCatalinas,
} from '../src/features/reportes_extra/catalinasExcelParser.ts';
import {
  construirTablaExcelConciliacionFilas,
  construirTablaExcelPrestamosReconstruidos,
  etiquetaCategoriaConciliacion,
} from '../src/features/reportes_extra/catalinasConciliacion.ts';
import {
  claseBadgeEstadoControlSimple,
  construirCsvImputacionCatalinas,
  construirTablaExcelControlSimple,
  etiquetaEstadoControlSimple,
} from '../src/features/reportes_extra/catalinasControlSimple.ts';
import {
  construirPayloadLotes,
  construirTablaExcelDetalleLote,
  construirTablaExcelLotes,
  etiquetaClasificacionLote,
} from '../src/features/reportes_extra/catalinasLotes.ts';
import { TIPOS_REPORTE_EXTRA } from '../src/features/reportes_extra/reportesExtra.ts';
import { agregarTablaExcel } from '../src/features/reportes/exportarReporte.ts';

test('TIPOS_REPORTE_EXTRA expone Catalinas, Amsesa e impagos en el selector', () => {
  assert.deepEqual(
    TIPOS_REPORTE_EXTRA.map((t) => t.id),
    [
      'catalinas-cobros',
      'catalinas-cartera',
      'catalinas-conciliacion',
      'catalinas-control-simple',
      'catalinas-lotes',
      'amsesa-personas',
      'impagos',
      'catalinas-control-multiple',
      'cuenta-corriente-huarpes',
    ]
  );
});

test('normalizarFechaExcel y normalizarImporteExcel manejan seriales Excel y ruido flotante', () => {
  assert.equal(normalizarFechaExcel(46265), '2026-08-31');
  assert.equal(normalizarFechaExcel('31/08/2026'), '2026-08-31');
  assert.equal(normalizarFechaExcel('2026-08-31'), '2026-08-31');
  assert.equal(normalizarImporteExcel(2541.3000000000002), 2541.3);
  assert.equal(normalizarImporteExcel('$ 58.262,04'), 58262.04);
  assert.equal(normalizarImporteExcel(0), null);
});

test('parsearFilasRendicionCatalinas conserva duplicados (haber + mora) y omite TOTAL/vacías', () => {
  const matriz = [
    [28690479, 'DELGADO ANA LAURA', 2541.3000000000002, 46265, 'CATALINAS CAPITAL M.'],
    [28690479, 'DELGADO ANA LAURA', 2541.3000000000002, 46265, 'CATALINAS CAPITAL M.'],
    [null, null, null, null, null],
    [null, 'TOTAL', { result: 5082.6 }, null, null],
  ];
  const res = parsearFilasRendicionCatalinas(matriz, 'LIQUIDACION_AGO26.xlsx');
  assert.equal(res.error, undefined);
  assert.ok(res.lote);
  assert.equal(res.lote.cantidadFilas, 2);
  assert.equal(res.lote.importeTotal, 5082.6);
  assert.deepEqual(res.lote.fechasDetectadas, ['2026-08-31']);
  assert.equal(res.lote.filas[0].fila_excel, 1);
  assert.equal(res.lote.filas[1].fila_excel, 2);
});

test('parsearFilasRendicionCatalinas detecta columnas desplazadas con fila 1 vacía (formatos Huarpes)', () => {
  const matriz = [
    [null, null, null, null, null, null, null, null, null, null],
    [64, 729, 33008674, 44, 'AGUERO DANIELA LOURDES', 1827.43, 6802, 45807, 45807, 32],
    [64, 712, 33008674, 48, 'AGUERO DANIELA LOURDES', 5212.9799999999996, 6802, 45807, 45807, 43],
    [null, null, null, null, 'TOTAL', { result: 7040.41 }, null, null, null, null],
  ];
  const res = parsearFilasRendicionCatalinas(matriz, '5 - LIQUIDACION - MAYO 2025.xlsx');
  assert.equal(res.error, undefined);
  assert.ok(res.lote);
  assert.equal(res.lote.cantidadFilas, 2);
  assert.equal(res.lote.filas[0].dni, '33008674');
  assert.equal(res.lote.filas[0].nombre, 'AGUERO DANIELA LOURDES');
  assert.equal(res.lote.filas[0].importe, 1827.43);
  assert.equal(res.lote.filas[0].fecha, '2025-05-30');
  assert.equal(res.lote.importeTotal, 7040.41);
});

test('parsearCsvRendicionCatalinas detecta delimitador punto y coma y salta encabezado', () => {
  const csv = [
    'DNI;Nombre;Importe;Fecha;Prestador',
    '34776005;MONTENEGRO;4825,33;31/08/2026;CATALINAS',
    ';TOTAL;4825,33;;',
  ].join('\n');
  const res = parsearCsvRendicionCatalinas(csv, 'rendicion.csv');
  assert.ok(res.lote);
  assert.equal(res.lote.cantidadFilas, 1);
  assert.equal(res.lote.filas[0].dni, '34776005');
  assert.equal(res.lote.filas[0].importe, 4825.33);
  assert.equal(res.lote.filas[0].fecha, '2026-08-31');
});

test('construirPayloadCartera valida DNIs, idprestamo y rangos de períodos', () => {
  const ok = construirPayloadCartera({
    dnis: '28690479, 34776005',
    idprestamo: '328748',
    periodoDesde: '2025-01',
    periodoHasta: '2026-08',
    soloConNovedades: true,
  });
  assert.deepEqual(ok.payload, {
    dnis: '28690479,34776005',
    idprestamo: 328748,
    periodo_desde: '202501',
    periodo_hasta: '202608',
    solo_con_novedades: true,
  });

  const badRange = construirPayloadCartera({
    dnis: '',
    idprestamo: '',
    periodoDesde: '2026-08',
    periodoHasta: '2026-05',
    soloConNovedades: true,
  });
  assert.ok(badRange.error);
});

test('exportadores ExcelJS de 02 y 03 arman libros válidos con sus hojas', () => {
  const libro = new ExcelJS.Workbook();
  agregarTablaExcel(
    libro,
    'Cartera',
    construirTablaExcelCarteraPrestamos([
      {
        dni: '28690479',
        nombre_persona: 'DELGADO ANA LAURA',
        idprestamo: 328748,
        estado_prestamo: 'ACT LIQUIDADO',
        importe_cuota: 2541.3,
        plazo: 18,
        cuotas_totales: 18,
        cuotas_saldadas: 10,
        cuotas_parciales: 1,
        cuotas_impagas: 7,
        saldo_total: 45743.4,
        saldo_impago_mv: 18695.4,
        total_aplicado: 25413,
        total_error_68: 2541.3,
        total_sin_aplicar: 0,
        total_error_menos_uno: 0,
        cantidad_errores: 1,
        diagnostico: 'ERROR_IMPUTABLE',
      },
    ])
  );
  const tablaCuotas = construirTablaExcelCarteraCuotas([]);
  const idxCuota = tablaCuotas.columnas.findIndex((c) => c.key === 'idcuota');
  const idxPeriodo = tablaCuotas.columnas.findIndex((c) => c.key === 'periodo_haber');
  assert.equal(idxCuota + 1, idxPeriodo);
  agregarTablaExcel(libro, 'Cuotas', tablaCuotas);
  agregarTablaExcel(libro, 'Conciliacion', construirTablaExcelConciliacionFilas([]));
  agregarTablaExcel(libro, 'Reconstruidos', construirTablaExcelPrestamosReconstruidos([]));
  agregarTablaExcel(
    libro,
    'Control Simple',
    construirTablaExcelControlSimple([
      {
        fila_excel: 3,
        fecha: '2026-08-31',
        dni: '28690479',
        nombre: 'DELGADO ANA LAURA',
        importe: 2541.3,
        estado: 'NO_COBRADO',
        cobrado_en_otro_periodo: false,
        subestado_flexible: 'DENTRO_FLEXIBLE',
        importe_cercano: 2541.3,
        diferencia_importe: 0,
        diferencia_pct: 0,
        idcobro: 370958,
        periodo_haber_lote: '202608',
        fecha_recepcion_lote: '2026-09-30',
        idprestamo: 328748,
        cuota_periodo: '2023-10',
        numero_cuota: null,
        haber_imputacion_csv: '202310',
        importe_imputacion_csv: 2541.3,
        detalle_oracle: 'Error 68: CUOTA INEXISTENTE',
      },
    ])
  );

  assert.equal(libro.worksheets.length, 5);
  assert.equal(etiquetaEstadoControlSimple('COBRADO'), 'Cobrado');
  assert.equal(etiquetaEstadoControlSimple('COBRADO', true), 'Cobrado (otro período)');
  assert.equal(etiquetaEstadoControlSimple('NO_COBRADO'), 'No cobrado');
  assert.equal(
    etiquetaEstadoControlSimple('NO_COBRADO', false, 'IMPORTE_EXACTO'),
    'No cobrado (Importe exacto)'
  );
  assert.equal(
    etiquetaEstadoControlSimple('NO_COBRADO', false, 'DENTRO_FLEXIBLE'),
    'No cobrado (Dentro del flexible)'
  );
  assert.equal(
    etiquetaEstadoControlSimple('NO_COBRADO', false, 'ATENCION'),
    'No cobrado (Atención)'
  );
  assert.equal(
    claseBadgeEstadoControlSimple('COBRADO', true),
    'reportes-estado reportes-estado-pendiente'
  );
  assert.equal(
    claseBadgeEstadoControlSimple('NO_COBRADO', false, 'IMPORTE_EXACTO'),
    'reportes-estado reportes-estado-vencida'
  );
  assert.equal(
    claseBadgeEstadoControlSimple('NO_COBRADO', false, 'DENTRO_FLEXIBLE'),
    'reportes-estado reportes-estado-vencida'
  );
  assert.equal(
    claseBadgeEstadoControlSimple('NO_COBRADO', false, 'ATENCION'),
    'reportes-estado reportes-estado-vencida'
  );
  assert.equal(etiquetaDiagnosticoCartera('POSIBLE_SOBRANTE'), 'Posible sobrante (saldado)');
  assert.equal(
    etiquetaCategoriaConciliacion('SOBRANTE_SIMULACION'),
    'Excedente (deuda cubierta por rendiciones previas)'
  );
});

test('construirPayloadLotes y exportadores ExcelJS de Reporte 05 validan y arman hojas', () => {
  const ok = construirPayloadLotes({
    periodoDesde: '2025-01',
    periodoHasta: '2026-09',
    incluirCancelaciones: true,
  });
  assert.deepEqual(ok.payload, {
    periodo_desde: '202501',
    periodo_hasta: '202609',
    incluir_cancelaciones: true,
  });

  const bad = construirPayloadLotes({
    periodoDesde: '2026-09',
    periodoHasta: '2026-01',
    incluirCancelaciones: false,
  });
  assert.ok(bad.error);

  const libro = new ExcelJS.Workbook();
  agregarTablaExcel(
    libro,
    'Lotes Huarpes',
    construirTablaExcelLotes([
      {
        idcobro: 369097,
        periodo_haber: '202602',
        fecha_recepcion: '2026-03-10',
        idtipocobro: 1,
        tipo_cobro: 'COBRO ENTE',
        clasificacion: 'MASIVO',
        cant_registros_lote: 3200,
        filas_aplicadas_68: 110,
        importe_aplicado_68: 1400000,
        filas_error_68: 5,
        importe_error_68: 50000,
        filas_sin_aplicar_68: 0,
        importe_sin_aplicar_68: 0,
        cuota_min_periodo: '202405',
        cuota_max_periodo: '202601',
        alertas: ['Aplica cuotas solo hasta 2026-01'],
      },
    ])
  );
  agregarTablaExcel(
    libro,
    'Detalle Lote',
    construirTablaExcelDetalleLote({
      idcobro: 369097,
      periodo_haber: '202602',
      fecha_recepcion: '2026-03-10',
      tipo_cobro: 'COBRO ENTE',
      total_filas: 1,
      importe_aplicado: 2541.3,
      importe_error: 0,
      importe_sin_aplicar: 0,
      filas: [
        {
          idcobroreg: 1,
          dni: '28690479',
          nombre_persona: 'DELGADO ANA LAURA',
          idprestamo: 328748,
          periodo_cuota: '202601',
          importe: 2541.3,
          estado: 'APLICADO',
          detalle_error: null,
        },
      ],
    })
  );

  assert.equal(libro.worksheets.length, 2);
  assert.equal(etiquetaClasificacionLote('MASIVO'), 'Masivo Huarpes');
  assert.equal(etiquetaClasificacionLote('CANCELACION'), 'Cancelación anticipada');
});

test('construirCsvImputacionCatalinas genera CSV sin cabecera solo para exactos y flexibles sin repetir haber', () => {
  const filas = [
    {
      fila_excel: 1,
      fecha: '2026-04-30',
      dni: '20003880',
      nombre: 'TORRES',
      importe: 2746.78,
      estado: 'NO_COBRADO',
      cobrado_en_otro_periodo: false,
      subestado_flexible: 'DENTRO_FLEXIBLE',
      importe_cercano: 2746.72,
      diferencia_importe: 0.06,
      diferencia_pct: 0,
      idcobro: 370057,
      periodo_haber_lote: '202604',
      fecha_recepcion_lote: '2026-07-15',
      idprestamo: 338551,
      cuota_periodo: '2025-12',
      numero_cuota: null,
      haber_imputacion_csv: '202512',
      importe_imputacion_csv: 2746.72,
      detalle_oracle: 'Error -1',
    },
    {
      fila_excel: 2,
      fecha: '2026-04-30',
      dni: '32399362',
      nombre: 'MARTINEZ',
      importe: 98981.14,
      estado: 'NO_COBRADO',
      cobrado_en_otro_periodo: false,
      subestado_flexible: 'IMPORTE_EXACTO',
      importe_cercano: 98981.14,
      diferencia_importe: 0,
      diferencia_pct: 0,
      idcobro: 370057,
      periodo_haber_lote: '202604',
      fecha_recepcion_lote: '2026-07-15',
      idprestamo: 339846,
      cuota_periodo: '2026-04',
      numero_cuota: null,
      haber_imputacion_csv: '202604',
      importe_imputacion_csv: 98981.14,
      detalle_oracle: 'Error -1',
    },
    {
      fila_excel: 3,
      fecha: '2026-04-30',
      dni: '34776005',
      nombre: 'MONTENEGRO',
      importe: 4825.33,
      estado: 'NO_COBRADO',
      cobrado_en_otro_periodo: false,
      subestado_flexible: 'ATENCION',
      importe_cercano: 7052.4,
      diferencia_importe: -2227.07,
      diferencia_pct: 31.58,
      idcobro: 370057,
      periodo_haber_lote: '202604',
      fecha_recepcion_lote: '2026-07-15',
      idprestamo: null,
      cuota_periodo: null,
      numero_cuota: null,
      haber_imputacion_csv: null,
      importe_imputacion_csv: null,
      detalle_oracle: 'Fuera del flexible',
    },
  ];

  const csv = construirCsvImputacionCatalinas(filas, 68);
  assert.equal(csv, '68,338551,202512,2746.72\r\n68,339846,202604,98981.14');
});
