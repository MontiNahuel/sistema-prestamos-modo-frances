"""Regression fixtures for the SELECT; Oracle is also validated read-only.

SQLite uses numeric days to exercise Oracle TRUNC(date) + 1 boundaries.
Run: python -m unittest discover -s tests -p test_revisar_cobrados.py
"""
import sqlite3
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class RevisarCobradosTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.db.create_function('TRUNC', 1, lambda n: None if n is None else int(n))
        self.db.create_function('TRUNC', 2, lambda n, _: 1 + (int(n) - 1) // 30 * 30)
        self.db.create_function('ADD_MONTHS', 2, lambda n, meses: n + 30 * meses)
        self.db.create_function('TO_CHAR', 1, str)
        self.db.create_function('LPAD', 3, lambda valor, ancho, relleno: valor.rjust(ancho, relleno))
        self.db.create_function('TO_NUMBER', 1, lambda v: None if v is None else int(v))
        self.db.create_function('REGEXP_LIKE', 2, lambda v, p: v is not None and re.fullmatch(p, v) is not None)
        self.db.create_function('NVL', 2, lambda a, b: b if a is None else a)
        self.db.executescript('''
          CREATE TABLE dual(dummy);
          INSERT INTO dual VALUES('X');
          CREATE TABLE bna_presentacionmensualenvio(idpresentacionmensualenv, fechageneracion);
          CREATE TABLE mp_presentacionmensualenvio(idpresentacionmensualenv, fechageneracion, idcanalcobrosalida, idtipoprestamo,periodohaber);
          CREATE TABLE cobrobnadetalle(idpresentacionmensualenv,idcobrobna,idcobrobnareg,idprestador,idprestamo,idcuota,importe,coderror,nrocuenta,idtipoprestamo,vinculacion,descripcion);
          CREATE TABLE cobrompdetalle(idpresentacionmensualenv,idcobromp,idcobrompreg,idprestador,idprestamo,idcuota,importe,coderror,bloque1cbu,bloque2cbu,idcanal,referencia,periodohaber,prestacion,fechavtoorig,fechacompensacion,fecharendicion,codigotransaccion,idpersona,notificaciones,fecharechazo);
          CREATE TABLE cobrobna(idcobrobna,actuafec,idestadocobrobna,idcanal,idcobro);
          CREATE TABLE cobromp(idcobromp,actuafec,idestadocobromp);
          CREATE TABLE cobro(idcobro,idtipocobro,idcanal,idtipoprestamo,fecharecepcion);
          CREATE TABLE cobrodetalle(idcobro,idcobroreg,periodohaber,importe,idprestador,idprestamo,idestadocobro,fechaultact,numerodescuento);
          CREATE TABLE sc_fe_factura_origen(idcobro,idcobroreg,comprobante_afip,idfactura,idprestador,idprestamo,idpresentacionmensualenv,idcobromp);
          CREATE TABLE sc_fe_factura(idfactura,puntoventa,comp_desde,comp_hasta,cae,idtipocomprobante,comp_fecha,documentonro,importetotal);
          CREATE TABLE sc_fe_tipocomprobante(idtipocomprobante,descripcion);
          CREATE TABLE prestamocuentacorriente(idprestamoctacte,idcobro,idcobroreg,idprestador,idprestamo,idcuota,idtipomovimiento,fechamovimiento,importe,idestadoctacte,ajuste);
          CREATE TABLE bna_presentacionmensual(idpresentacionmensualenv,idprestador,idprestamo,idcuota,periodohaber,estado,importe_cs);
          CREATE TABLE mp_presentacionmensual(idpresentacionmensualenv,idprestador,idprestamo,idcuota,periodohaber,descripcion,importecs,idpresentacionmensualenvreg,idnumerodescuento,importe_ajust,idpersona);
          CREATE TABLE mp_canalcobro(idcanalcobro,descripcion);
          CREATE TABLE prestamo(idprestador,idprestamo,idtipoprestamo,idcanal,idtablaprestamo,idpersona,recargo);
          CREATE TABLE tablaprestamo(idtablaprestamo,idtipotabla,descripcion);
          CREATE TABLE tipotablaprestamo(idtipotablaprestamo,descripcion);
          CREATE TABLE persona(idpersona,documento_nro,iddocumento_tipo);
          CREATE TABLE prestamocuotas(idprestador,idprestamo,idcuota,periodohaber);
          CREATE TABLE tipoprestamo(idtipoprestamo,descripcion);
          CREATE TABLE prestador(idprestador,descripcion);
          CREATE TABLE mv_prestamos_mora_completa(idprestamo,idcuota,fechageneracion,periodohaber,tipo_prestamo,prestador,estado_presentacion,motivo_mora,tipotabla,nomtabla,documento_nro);
          INSERT INTO prestador VALUES(66,'Cooperativa');
          INSERT INTO tipoprestamo VALUES(1,'Producto A');
          INSERT INTO prestamo VALUES(66,101,1,2,3,4,0);
          INSERT INTO tablaprestamo VALUES(3,5,'Plan Gold');
          INSERT INTO tipotablaprestamo VALUES(5,'Consumo');
          INSERT INTO persona VALUES(4,'11223344',1);
          INSERT INTO prestamocuotas VALUES(66,101,1,'202611');
          INSERT INTO mp_canalcobro VALUES(1,'BAPRO');
          INSERT INTO bna_presentacionmensualenvio VALUES(7,10.5),(8,11.9999),(9,12);
          INSERT INTO mp_presentacionmensualenvio VALUES(7,10.5,1,1,'202611');
          INSERT INTO cobrobnadetalle VALUES(7,1,1,66,101,1,75.25,'0',' 000321 ',1,'7-1',NULL);
          INSERT INTO cobrobnadetalle VALUES(7,1,2,66,101,1,900,'R10',NULL,1,'7-2',NULL);
          INSERT INTO cobrobnadetalle VALUES(8,2,1,66,101,1,10.50,'0',NULL,1,'8-1',NULL);
          INSERT INTO cobrobnadetalle VALUES(9,3,1,66,101,1,800,'0',NULL,1,'9-1',NULL);
          INSERT INTO cobrompdetalle VALUES(7,4,1,66,101,1,20.15,' ok ',' 00000001 ','00000000000002',9,'7-1','202510','P',10,10,10,'72',4,NULL,NULL);
          INSERT INTO cobrobna VALUES(1,10.7,2,1,NULL);
          INSERT INTO cobromp VALUES(4,10.7,2);
          INSERT INTO cobro VALUES(100,1,1,1,10),(101,1,2,1,11);
          INSERT INTO cobrodetalle VALUES(100,1,'202611',70.25,66,101,2,10.98,'p1'),(101,1,'202510',20.15,66,101,2,11.7,'p1');
          INSERT INTO prestamocuentacorriente VALUES(11,100,1,66,101,1,2,10.9,69.25,1,1),(12,101,1,66,101,1,2,11.3,20.15,1,0);
          INSERT INTO bna_presentacionmensual VALUES(7,66,101,1,'202611',0,5.00);
          INSERT INTO mp_presentacionmensual VALUES(7,66,101,1,'202510','OK',0,1,'0000000100000000000003',20.15,4);
          INSERT INTO mv_prestamos_mora_completa VALUES(101,1,10.5,'202611','Producto A','Cooperativa','COBRADO','OK','Consumo','Plan Gold',11223344);
          INSERT INTO mv_prestamos_mora_completa SELECT * FROM mv_prestamos_mora_completa;
          INSERT INTO mv_prestamos_mora_completa VALUES(101,1,11.9999,'202611','Producto A','Cooperativa','COBRADO',NULL,'Consumo','Plan Gold',11223344);
          INSERT INTO mv_prestamos_mora_completa VALUES(101,1,12,'202611','Producto A','Cooperativa','COBRADO',NULL,'Consumo','Plan Gold',11223344);
        ''')

    def tearDown(self):
        self.db.close()

    def query(self, **changes):
        params = dict(periodo_haber='202611', fecha_desde=10, fecha_hasta=11, tipo_prestamo=None, lista=None, banco_id=None, prestador_id=None)
        params.update(changes)
        sql = (ROOT / 'app/features/revisar_cobrados/consulta.sql').read_text(encoding='utf-8').replace('prestaprod.', '')
        return self.db.execute(sql, params).fetchall()

    def test_cobro_real_sin_multiplicar_duplicados_mv(self):
        rows = self.query()
        self.assertEqual(len(rows), 3)
        self.assertAlmostEqual(sum(r['importe_cobrado'] for r in rows), 105.90)
        self.assertEqual(len({(r['fuente_cobro'], r['id_cobro'], r['id_registro']) for r in rows}), 3)

    def test_facturas_vinculadas_al_cobro_contable_sin_duplicar_filas(self):
        self.assertEqual(self.query(lista='MP / BAPRO - 7')[0]['estado_facturacion'], 'Clave contable sin coincidencia en SC_FE_FACTURA_ORIGEN')
        self.db.executescript('''
            INSERT INTO sc_fe_factura_origen(idcobro,idcobroreg,comprobante_afip,idfactura) VALUES
                (100,1,12345,1),(100,1,12345,2),(100,1,-1,3),
                (101,1,-1,4),(101,1,NULL,5),(101,2,99999,6),(4,1,88888,7);
            INSERT INTO sc_fe_factura(idfactura,puntoventa,comp_desde,comp_hasta,cae,idtipocomprobante)
                VALUES (1,7,12345,12345,'12345678901234',6);
            INSERT INTO sc_fe_tipocomprobante VALUES (6,'Factura B');
        ''')
        filas = {r['lista_cobro']: r['comprobante_afip'] for r in self.query()}
        self.assertEqual(filas, {
            'BNA / BNA - 7': '12345',
            'BNA / BNA - 8': 'no encontrado',
            'MP / BAPRO - 7': 'no encontrado',
        })
        self.assertEqual(self.query(lista='MP / BAPRO - 7')[0]['estado_facturacion'], 'Registro de facturación sin comprobante válido')
        self.assertEqual(self.query(lista='BNA / BNA - 8')[0]['estado_facturacion'], 'Cobro contable sin identificar')
        bna = self.query(lista='BNA / BNA - 7')[0]
        self.assertEqual(bna['numero_comprobante'], '00007-00012345')
        self.assertEqual(bna['tipo_comprobante'], 'Factura B')
        self.db.execute('INSERT INTO sc_fe_factura_origen(idcobro,idcobroreg,comprobante_afip,idfactura) VALUES(101,1,12346,8),(101,1,12347,9)')
        self.assertEqual(self.query(lista='MP / BAPRO - 7')[0]['comprobante_afip'], '2 comprobantes')
        self.assertIsNone(self.query(lista='MP / BAPRO - 7')[0]['numero_comprobante'])
        self.assertEqual(len(self.query()), 3)

    def test_factura_mp_puede_vincularse_sin_asiento_conciliado(self):
        self.db.executescript("""
            UPDATE cobro SET fecharecepcion = 10 WHERE idcobro = 101;
            INSERT INTO sc_fe_factura_origen VALUES (101,1,161540,1044117,66,101,7,4);
            INSERT INTO sc_fe_factura VALUES (1044117,7,161540,161540,'12345678901234',6,22,11223344,20.15);
            INSERT INTO sc_fe_tipocomprobante VALUES (6,'Factura B');
        """)
        mp = self.query(lista='MP / BAPRO - 7')[0]
        self.assertIsNone(mp['id_movimiento'])
        self.assertEqual(mp['numero_comprobante'], '00007-00161540')
        self.assertEqual(mp['estado_facturacion'], 'Con comprobante vinculado')
        self.db.execute('UPDATE sc_fe_factura_origen SET idcobro=NULL, idcobroreg=NULL, comprobante_afip=-1')
        self.assertEqual(self.query(lista='MP / BAPRO - 7')[0]['numero_comprobante'], '00007-00161540')
        self.db.execute('UPDATE sc_fe_factura SET documentonro = 999')
        self.assertIsNone(self.query(lista='MP / BAPRO - 7')[0]['numero_comprobante'])
        self.db.executescript("""
            UPDATE sc_fe_factura SET documentonro = 11223344;
            INSERT INTO sc_fe_factura_origen VALUES (NULL,NULL,161541,1044118,66,101,7,4);
            INSERT INTO sc_fe_factura VALUES (1044118,7,161541,161541,'12345678901235',6,22,11223344,20.15);
        """)
        self.assertIsNone(self.query(lista='MP / BAPRO - 7')[0]['numero_comprobante'])
        self.assertEqual(len(self.query()), 3)

    def test_concilia_descuento_de_recargo_sin_confundir_importes(self):
        self.db.executescript("""
            UPDATE prestamo SET recargo = 0.25;
            UPDATE prestamocuentacorriente SET importe = 15.12, ajuste = 1 WHERE idcobro = 101;
        """)
        mp = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(mp['id_movimiento'], 12)
        self.assertEqual(mp['importe_aplicado'], 15.12)
        self.assertEqual(mp['importe_cobrado'], 20.15)
        self.db.execute('UPDATE prestamocuentacorriente SET importe = 15.11 WHERE idcobro = 101')
        self.assertIsNone(self.query(lista='MP / BAPRO - 7')[0]['id_movimiento'])

    def test_bna_concilia_fecha_posterior_solo_con_lote_explicito_y_detalle_coincidente(self):
        self.db.executescript("""
            UPDATE prestamocuentacorriente SET fechamovimiento = 11.9 WHERE idcobro = 100;
            UPDATE cobrodetalle SET fechaultact = 11.95 WHERE idcobro = 100;
        """)
        self.assertIsNone(self.query(lista='BNA / BNA - 7')[0]['id_movimiento'])
        self.db.execute('UPDATE cobrobna SET idcobro = 100 WHERE idcobrobna = 1')
        self.assertEqual(self.query(lista='BNA / BNA - 7')[0]['id_movimiento'], 11)
        self.db.execute('UPDATE cobrodetalle SET fechaultact = 12 WHERE idcobro = 100')
        self.assertIsNone(self.query(lista='BNA / BNA - 7')[0]['id_movimiento'])

    def test_limite_inclusivo_y_listas_sin_colision_de_bancos(self):
        rows = self.query(lista='BNA / BNA - 7')
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['importe_cobrado'], 75.25)
        self.assertEqual(len(self.query(lista='MP / BAPRO - 7')), 1)
        self.assertEqual(len(self.query(fecha_desde=11)), 1)
        self.db.execute("UPDATE mp_canalcobro SET descripcion='BNA'")
        self.assertEqual(len(self.query(lista='BNA / BNA - 7')), 1)
        self.assertEqual(len(self.query(lista='MP / BNA - 7')), 1)

    def test_filtros_tipo_periodo_y_opcionales(self):
        self.assertEqual(self.query(tipo_prestamo='Otro'), [])
        self.assertEqual(self.query(periodo_haber='202610'), [])
        self.assertEqual(len(self.query(periodo_haber=None)), 3)
        self.assertEqual(self.query(lista='No existe'), [])

    def test_desde_y_hasta_se_aplican_por_separado(self):
        self.assertEqual(len(self.query(periodo_haber=None, fecha_desde=None, fecha_hasta=None)), 4)
        self.assertEqual(len(self.query(periodo_haber=None, fecha_desde=11, fecha_hasta=None)), 2)
        self.assertEqual(len(self.query(periodo_haber=None, fecha_desde=None, fecha_hasta=10)), 2)

    def test_filtro_banco_usa_canal_de_salida_y_separa_bna(self):
        self.assertEqual([f['fuente_cobro'] for f in self.query(banco_id=0)], ['BNA', 'BNA'])
        self.assertEqual([f['fuente_cobro'] for f in self.query(banco_id=1)], ['MP'])

    def test_prestador_filtra_bna_y_mp_y_muestra_su_nombre(self):
        self.db.executescript("""
            INSERT INTO prestador VALUES(67,'Otro prestador');
            INSERT INTO mp_presentacionmensual VALUES(7,67,102,1,'202510','OK',0,2,NULL,30,4);
        """)
        self.assertEqual({r['prestador'] for r in self.query(prestador_id=66)}, {'Cooperativa'})
        self.assertEqual({r['fuente_cobro'] for r in self.query(prestador_id=66)}, {'MP', 'BNA'})
        self.assertEqual([r['prestador'] for r in self.query(prestador_id=67)], ['Otro prestador'])
        self.assertEqual(len(self.query()), 4)
        self.assertEqual(self.query(prestador_id=68), [])

    def test_rechazado_no_se_vuelve_exitoso_por_otra_respuesta(self):
        self.db.execute("UPDATE cobrobnadetalle SET coderror='NO COBRADO' WHERE idcobrobna=1 AND idcobrobnareg=1")
        self.assertEqual(len(self.query()), 2)

    def test_datos_aplicacion_solo_con_movimiento_contable_univoco(self):
        bna = self.query(lista='BNA / BNA - 7')[0]
        mp = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(bna['numero_cuenta'], '000321')
        self.assertEqual(mp['numero_cuenta'], '0000000100000000000002')
        self.assertEqual(bna['tipo_producto'], 'Consumo')
        self.assertEqual(bna['plan_producto'], 'Plan Gold')
        self.assertEqual(bna['importe_cobrado'], 75.25)
        self.assertEqual(bna['importe_aplicado'], 69.25)
        self.assertEqual(bna['cuota_social_verificada'], 5)
        self.assertEqual(mp['cuota_social_verificada'], 0)
        self.assertEqual(bna['fecha_aplicacion'], 10.98)
        self.assertEqual(bna['fecha_movimiento'], 10.9)
        self.assertEqual((bna['codigo_respuesta'], bna['estado_presentacion'], bna['motivo_respuesta']), ('0', 'COBRADO', 'OK'))
        self.assertEqual((mp['codigo_respuesta'], mp['estado_presentacion']), ('ok', 'OK'))
        self.assertEqual(bna['fecha_recepcion'], 10.7)
        self.assertEqual(mp['fecha_recepcion'], 10.7)
        self.assertEqual(mp['fecha_aplicacion'], 11.7)
        self.assertEqual(mp['fecha_movimiento'], 11.3)
        self.assertEqual(str(mp['dni']), '11223344')
        self.assertIsNone(self.query(lista='BNA / BNA - 8')[0]['fecha_aplicacion'])
        self.assertIsNone(self.query(lista='BNA / BNA - 8')[0]['cuota_social_verificada'])
        self.db.execute('INSERT INTO prestamocuentacorriente VALUES(13,100,1,66,101,1,2,10.95,69.25,1,1)')
        self.db.execute('INSERT INTO sc_fe_factura_origen(idcobro,idcobroreg,comprobante_afip,idfactura) VALUES(100,1,12345,1)')
        ambiguo = self.query(lista='BNA / BNA - 7')[0]
        self.assertIsNone(ambiguo['fecha_aplicacion'])
        self.assertEqual(ambiguo['comprobante_afip'], '12345')
        self.assertIsNone(ambiguo['fecha_movimiento'])
        self.db.execute('UPDATE prestamocuentacorriente SET fechamovimiento = 10.9 WHERE idprestamoctacte = 13')
        misma_fecha = self.query(lista='BNA / BNA - 7')[0]
        self.assertEqual(misma_fecha['fecha_movimiento'], 10.9)
        self.assertIsNone(misma_fecha['id_movimiento'])
        self.assertEqual(len(self.query()), 3)

    def test_completa_metadatos_desde_el_prestamo(self):
        self.db.execute('UPDATE mv_prestamos_mora_completa SET documento_nro=NULL, tipotabla=NULL, nomtabla=NULL')
        self.db.execute('UPDATE mp_presentacionmensual SET idpersona=999')
        bna = self.query(lista='BNA / BNA - 7')[0]
        mp = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual((str(bna['dni']), bna['tipo_producto'], bna['plan_producto']), ('11223344', 'Consumo', 'Plan Gold'))
        self.assertEqual(str(mp['dni']), '11223344')

    def test_mp_prioriza_datos_mv_del_mismo_haber_y_fecha_sin_cambiar_la_respuesta(self):
        self.db.execute("UPDATE mv_prestamos_mora_completa SET nomtabla='Plan histórico' WHERE fechageneracion = 10.5")
        mp = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(mp['plan_producto'], 'Plan histórico')
        self.assertEqual(mp['codigo_respuesta'], 'ok')
        self.assertEqual(mp['importe_cobrado'], 20.15)
        self.db.execute("UPDATE mv_prestamos_mora_completa SET periodohaber='202609'")
        self.assertEqual(self.query(lista='MP / BAPRO - 7')[0]['plan_producto'], 'Plan Gold')

    def test_cuenta_mp_usa_la_presentacion_exacta_si_falta_cbu_en_respuesta(self):
        self.db.execute('UPDATE cobrompdetalle SET bloque1cbu = NULL')
        row = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(row['numero_cuenta'], '0000000100000000000003')
        self.db.execute("UPDATE cobrompdetalle SET referencia = 'sin referencia'")
        self.assertEqual(self.query(lista='MP / BAPRO - 7')[0]['numero_cuenta'], '0000000100000000000003')

    def test_aplicacion_mp_con_respuesta_ok_y_estado_de_presentacion_vacio(self):
        self.db.execute('UPDATE mp_presentacionmensual SET descripcion = NULL, importe_ajust = 100')
        fila = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(fila['importe_cobrado'], 20.15)
        self.assertEqual(fila['id_movimiento'], 12)
        self.assertEqual(fila['importe_movimiento'], 20.15)
        self.db.execute("UPDATE cobrompdetalle SET referencia = '7-99'")
        self.assertEqual(self.query(lista='MP / BAPRO - 7'), [])

    def test_reversiones_parciales_del_mes_y_atribucion_a_pago_unico(self):
        self.db.executescript("""
            INSERT INTO cobrodetalle VALUES
                (200,1,'202510',2.25,66,101,2,15,'p1'),
                (201,1,'202510',3.50,66,101,2,30.9,'p1'),
                (202,1,'202510',10,66,101,2,31,'p1'),
                (203,1,'202510',7,66,101,2,18,'otra');
            INSERT INTO prestamocuentacorriente VALUES
                (15,200,1,66,101,1,4,15,2.25,1,0),
                (16,201,1,66,101,1,4,30.9,3.50,1,0),
                (17,202,1,66,101,1,4,31,10,1,0),
                (18,203,1,66,101,1,4,18,7,1,0),
                (19,203,1,66,101,2,4,18,7,1,0);
        """)
        fila = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(fila['reversiones_mes'], 2)
        self.assertEqual(fila['primera_reversion_mes'], 15)
        self.assertEqual(fila['ultima_reversion_mes'], 30.9)
        self.assertEqual(fila['importe_revertido_mes'], 5.75)
        self.assertEqual(fila['reversiones_sin_atribuir'], 0)
        self.assertIsNone(self.query(lista='BNA / BNA - 8')[0]['reversiones_mes'])

        # Un pago de un lote ajeno al reporte también puede ser el origen del segundo impago.
        self.db.executescript("""
            INSERT INTO cobrodetalle VALUES(204,1,'202510',4,66,101,2,17,'p1'), (205,1,'202510',75,66,101,2,27,'p1');
            INSERT INTO prestamocuentacorriente VALUES(20,204,1,66,101,1,5,17,4,1,0), (21,205,1,66,101,1,4,27,75,1,0);
        """)
        fila = self.query(lista='MP / BAPRO - 7')[0]
        self.assertEqual(fila['reversiones_mes'], 3)
        self.assertEqual(fila['importe_revertido_mes'], 2.25)
        self.assertEqual(fila['reversiones_sin_atribuir'], 2)

    def test_mora_del_periodo_anterior_e_importacion_repetida_no_alteran_total_mp(self):
        self.db.execute('INSERT INTO cobromp VALUES(5,11,2)')
        self.db.execute('''
            INSERT INTO cobrompdetalle
            SELECT idpresentacionmensualenv,5,idcobrompreg,idprestador,idprestamo,idcuota,importe,coderror,
                   bloque1cbu,bloque2cbu,idcanal,referencia,periodohaber,prestacion,fechavtoorig,
                   fechacompensacion,fecharendicion,codigotransaccion,idpersona,notificaciones,fecharechazo
            FROM cobrompdetalle WHERE idcobromp = 4
        ''')
        self.db.execute('DELETE FROM mv_prestamos_mora_completa')
        filas = self.query(lista='MP / BAPRO - 7')
        self.assertEqual(len(filas), 1)
        self.assertEqual(filas[0]['periodohaber'], '202611')
        self.assertEqual(filas[0]['importe_cobrado'], 20.15)

    def test_aplicacion_agrupada_misma_fecha_sin_repetir_monto(self):
        self.db.execute("""
            INSERT INTO mp_presentacionmensual VALUES(7,66,101,1,'202510','OK',0,2,'0000000100000000000003',4.85,4)
        """)
        self.db.execute("""
            INSERT INTO cobrompdetalle
            SELECT idpresentacionmensualenv,idcobromp,2,idprestador,idprestamo,idcuota,4.85,coderror,
                   bloque1cbu,bloque2cbu,idcanal,'7-2',periodohaber,prestacion,fechavtoorig,
                   fechacompensacion,fecharendicion,codigotransaccion,idpersona,notificaciones,fecharechazo
            FROM cobrompdetalle WHERE idcobromp = 4
        """)
        self.db.execute('UPDATE cobrodetalle SET importe = 25 WHERE idcobro = 101')
        self.db.execute('UPDATE prestamocuentacorriente SET importe = 25 WHERE idprestamoctacte = 12')
        filas = self.query(lista='MP / BAPRO - 7')
        self.assertEqual([f['fecha_movimiento'] for f in filas], [11.3, 11.3])
        self.assertEqual([f['importe_aplicado'] for f in filas], [20.15, 4.85])

        self.db.execute('UPDATE mp_presentacionmensual SET importecs = 3 - idpresentacionmensualenvreg')
        self.db.execute('UPDATE cobrodetalle SET importe = 22 WHERE idcobro = 101')
        self.db.execute('UPDATE prestamocuentacorriente SET importe = 22 WHERE idprestamoctacte = 12')
        filas = self.query(lista='MP / BAPRO - 7')
        self.assertEqual([f['cuota_social_verificada'] for f in filas], [2, 1])
        self.db.execute('UPDATE mp_presentacionmensual SET importe_ajust = 2 WHERE idpresentacionmensualenvreg = 2')
        self.assertEqual([f['cuota_social_verificada'] for f in self.query(lista='MP / BAPRO - 7')], [None, None])


if __name__ == '__main__':
    unittest.main()
