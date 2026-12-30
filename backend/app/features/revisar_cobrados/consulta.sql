WITH parametros AS (
    SELECT CAST(:periodo_haber AS VARCHAR2(6)) AS periodo_haber,
           TRUNC(CAST(:fecha_desde AS DATE)) AS fecha_desde,
           TRUNC(CAST(:fecha_hasta AS DATE)) + 1 AS fecha_fin,
           CAST(:tipo_prestamo AS VARCHAR2(200)) AS tipo_prestamo,
           CAST(:banco_id AS NUMBER) AS banco_id,
           CAST(:prestador_id AS NUMBER) AS prestador_id,
           CAST(:lista AS VARCHAR2(400)) AS lista
    FROM dual
), cuotas_mv AS (
    SELECT /*+ materialize */ v.idprestamo, v.idcuota, v.fechageneracion,
           v.periodohaber, v.tipo_prestamo, v.prestador,
           CASE WHEN MIN(TRIM(v.tipotabla)) = MAX(TRIM(v.tipotabla))
                THEN MIN(TRIM(v.tipotabla)) END AS tipo_producto,
           CASE WHEN MIN(TRIM(v.nomtabla)) = MAX(TRIM(v.nomtabla))
                THEN MIN(TRIM(v.nomtabla)) END AS plan_producto,
           CASE WHEN MIN(v.documento_nro) = MAX(v.documento_nro)
                THEN TO_CHAR(MIN(v.documento_nro)) END AS dni,
           CASE WHEN MIN(TRIM(v.estado_presentacion)) = MAX(TRIM(v.estado_presentacion))
                THEN MIN(TRIM(v.estado_presentacion)) END AS estado_presentacion,
           CASE WHEN MIN(TRIM(v.motivo_mora)) = MAX(TRIM(v.motivo_mora))
                THEN MIN(TRIM(v.motivo_mora)) END AS motivo_respuesta
    FROM prestaprod.mv_prestamos_mora_completa v
    CROSS JOIN parametros p
    WHERE (p.fecha_desde IS NULL OR v.fechageneracion >= p.fecha_desde)
      AND (p.fecha_fin IS NULL OR v.fechageneracion < p.fecha_fin)
      AND (p.periodo_haber IS NULL OR v.periodohaber = p.periodo_haber)
      AND (p.tipo_prestamo IS NULL OR v.tipo_prestamo = p.tipo_prestamo)
      AND (p.prestador_id IS NULL OR EXISTS (
          SELECT 1 FROM prestaprod.prestador pe
          WHERE pe.idprestador = p.prestador_id AND pe.descripcion = v.prestador
      ))
      AND (UPPER(TRIM(v.estado_presentacion)) IN ('COBRADO', 'BAPRO', 'OK')
           OR UPPER(TRIM(v.motivo_mora)) = 'OK')
    GROUP BY v.idprestamo, v.idcuota, v.fechageneracion, v.periodohaber, v.tipo_prestamo, v.prestador
), bna AS (
    SELECT 'BNA' AS fuente_cobro, 'BNA' AS banco,
           e.idpresentacionmensualenv AS id_lista, v.fechageneracion,
           d.idcobrobna AS id_cobro, d.idcobrobnareg AS id_registro,
           d.idprestador, d.idprestamo, d.idcuota, d.importe AS importe_cobrado,
           d.importe AS importe_respuesta, TRIM(d.nrocuenta) AS numero_cuenta,
           h.actuafec AS fecha_recepcion, h.idestadocobrobna AS estado_lote,
           h.idcanal AS canal_imputacion, d.idtipoprestamo,
           v.periodohaber, v.periodohaber AS periodo_cuota,
           v.tipo_prestamo, COALESCE(v.tipo_producto, TRIM(tt.descripcion)) AS tipo_producto,
           COALESCE(v.plan_producto, TRIM(t.descripcion)) AS plan_producto,
           COALESCE(v.dni, TRIM(CAST(per.documento_nro AS VARCHAR2(32)))) AS dni,
           d.idcobrobnareg AS id_grupo,
           CASE WHEN h.idestadocobrobna = 2 THEN (
               SELECT SUM(b.importe_cs)
               FROM prestaprod.bna_presentacionmensual b
               WHERE b.idpresentacionmensualenv = e.idpresentacionmensualenv
                 AND b.idprestador = d.idprestador AND b.idprestamo = d.idprestamo
                 AND b.idcuota = d.idcuota AND b.periodohaber = v.periodohaber AND b.estado = 0
           ) END AS cuota_social,
           TRIM(d.coderror) AS codigo_respuesta, v.estado_presentacion,
           COALESCE(v.motivo_respuesta, TRIM(d.descripcion)) AS motivo_respuesta,
           CASE WHEN h.idcobro > 0 THEN h.idcobro END AS id_cobro_bna_contable,
           po.recargo
    FROM prestaprod.bna_presentacionmensualenvio e
    JOIN prestaprod.cobrobnadetalle d ON d.idpresentacionmensualenv = e.idpresentacionmensualenv
    JOIN prestaprod.prestador ent ON ent.idprestador = d.idprestador
    JOIN cuotas_mv v ON v.idprestamo = d.idprestamo AND v.idcuota = d.idcuota
                     AND v.fechageneracion = e.fechageneracion AND v.prestador = ent.descripcion
    LEFT JOIN prestaprod.cobrobna h ON h.idcobrobna = d.idcobrobna
    LEFT JOIN prestaprod.prestamo po ON po.idprestador = d.idprestador AND po.idprestamo = d.idprestamo
    LEFT JOIN prestaprod.tablaprestamo t ON t.idtablaprestamo = po.idtablaprestamo
    LEFT JOIN prestaprod.tipotablaprestamo tt ON tt.idtipotablaprestamo = t.idtipotabla
    LEFT JOIN prestaprod.persona per ON per.idpersona = po.idpersona AND per.iddocumento_tipo = 1
    CROSS JOIN parametros p
    WHERE TRIM(d.coderror) = '0' AND (p.banco_id IS NULL OR p.banco_id = 0)
      AND (p.prestador_id IS NULL OR d.idprestador = p.prestador_id)
), listas_mp AS (
    SELECT /*+ materialize */ e.idpresentacionmensualenv AS id_lista, e.fechageneracion,
           e.periodohaber, e.idcanalcobrosalida, NVL(c.descripcion, 'MP') AS banco,
           e.idtipoprestamo, tp.descripcion AS tipo_prestamo
    FROM prestaprod.mp_presentacionmensualenvio e
    JOIN prestaprod.tipoprestamo tp ON tp.idtipoprestamo = e.idtipoprestamo
    LEFT JOIN prestaprod.mp_canalcobro c ON c.idcanalcobro = e.idcanalcobrosalida
    CROSS JOIN parametros p
    WHERE (p.fecha_desde IS NULL OR e.fechageneracion >= p.fecha_desde)
      AND (p.banco_id IS NULL OR e.idcanalcobrosalida = p.banco_id)
      AND (p.fecha_fin IS NULL OR e.fechageneracion < p.fecha_fin)
      AND (p.periodo_haber IS NULL OR e.periodohaber = p.periodo_haber)
      AND (p.tipo_prestamo IS NULL OR tp.descripcion = p.tipo_prestamo)
      AND (p.lista IS NULL OR 'MP / ' || NVL(c.descripcion, 'MP') || ' - ' || TO_CHAR(e.idpresentacionmensualenv) = p.lista)
), respuestas_mp AS (
    SELECT /*+ materialize */ e.id_lista, d.idprestador, d.idprestamo, d.idcuota,
           d.idcobromp, d.idcobrompreg, d.importe, h.actuafec, h.idestadocobromp, TRIM(d.coderror) AS codigo_respuesta,
           -- Reproduce el grupo utilizado por DameDetallePorCanal al generar el asiento.
           MAX(d.idcobrompreg) OVER (
               PARTITION BY e.id_lista, d.idcobromp, d.idprestador, d.idprestamo, d.idcuota,
                   d.periodohaber, d.prestacion, d.fechavtoorig, d.fechacompensacion, d.fecharendicion,
                   d.codigotransaccion, d.bloque1cbu, d.bloque2cbu, d.idpersona,
                   d.coderror, d.notificaciones, d.fecharechazo
           ) AS id_grupo,
           CASE WHEN REGEXP_LIKE(TRIM(d.bloque1cbu), '^[0-9]{8}$')
                 AND REGEXP_LIKE(TRIM(d.bloque2cbu), '^[0-9]{14}$')
                THEN TRIM(d.bloque1cbu) || TRIM(d.bloque2cbu) END AS cuenta,
           CASE WHEN REGEXP_LIKE(TRIM(d.referencia), '^[0-9]+-[0-9]+$') THEN
               CASE WHEN TO_NUMBER(SUBSTR(TRIM(d.referencia), 1, INSTR(TRIM(d.referencia), '-') - 1)) = e.id_lista THEN
                   CASE WHEN e.idcanalcobrosalida = 3
                        THEN TO_NUMBER(SUBSTR(TRIM(d.referencia), INSTR(TRIM(d.referencia), '-') + 1, 6))
                        ELSE TO_NUMBER(SUBSTR(TRIM(d.referencia), INSTR(TRIM(d.referencia), '-') + 1)) END
               END
           END AS id_item
    FROM listas_mp e
    JOIN prestaprod.cobrompdetalle d ON d.idpresentacionmensualenv = e.id_lista
    LEFT JOIN prestaprod.cobromp h ON h.idcobromp = d.idcobromp
    CROSS JOIN parametros p
    WHERE UPPER(TRIM(d.coderror)) = 'OK'
      AND (p.prestador_id IS NULL OR d.idprestador = p.prestador_id)
), mp_unicas AS (
    -- Sólo se usa una respuesta para enriquecer el registro de presentación.
    SELECT r.*,
           ROW_NUMBER() OVER (
               PARTITION BY r.id_lista, r.id_item, r.idprestador, r.idprestamo, r.idcuota
               ORDER BY CASE WHEN r.idestadocobromp = 2 THEN 0 ELSE 1 END,
                        r.actuafec DESC NULLS LAST, r.idcobromp DESC, r.idcobrompreg DESC
           ) AS orden
    FROM respuestas_mp r
    WHERE r.id_item IS NOT NULL
), mp AS (
    -- Si la presentación no tiene estado, se acepta sólo una respuesta OK vinculada al ítem exacto.
    SELECT 'MP' AS fuente_cobro, e.banco, e.id_lista, e.fechageneracion,
           d.idcobromp AS id_cobro, m.idpresentacionmensualenvreg AS id_registro,
           m.idprestador, m.idprestamo, m.idcuota,
           CASE WHEN UPPER(TRIM(m.descripcion)) = 'OK' THEN NVL(m.importe_ajust, 0)
                ELSE d.importe END AS importe_cobrado,
           NVL(d.importe, m.importe_ajust) AS importe_respuesta,
           COALESCE(d.cuenta, CASE WHEN REGEXP_LIKE(TRIM(m.idnumerodescuento), '^[0-9]{22}$')
                                   THEN TRIM(m.idnumerodescuento) END) AS numero_cuenta,
           d.actuafec AS fecha_recepcion, d.idestadocobromp AS estado_lote,
           po.idcanal AS canal_imputacion, e.idtipoprestamo,
           e.periodohaber, m.periodohaber AS periodo_cuota,
           e.tipo_prestamo, COALESCE(v.tipo_producto, TRIM(tt.descripcion)) AS tipo_producto,
           COALESCE(v.plan_producto, TRIM(t.descripcion)) AS plan_producto,
           COALESCE(v.dni, TRIM(CAST(per.documento_nro AS VARCHAR2(32))),
                    TRIM(CAST(titular.documento_nro AS VARCHAR2(32)))) AS dni,
           d.id_grupo, m.importecs AS cuota_social,
           d.codigo_respuesta, TRIM(m.descripcion) AS estado_presentacion,
           CAST(NULL AS VARCHAR2(4000)) AS motivo_respuesta,
           CAST(NULL AS NUMBER) AS id_cobro_bna_contable, po.recargo
    FROM listas_mp e
    JOIN prestaprod.mp_presentacionmensual m ON m.idpresentacionmensualenv = e.id_lista
    -- La MV aporta datos históricos de la cuota; la respuesta se vincula por el ítem MP.
    LEFT JOIN prestaprod.prestador ent ON ent.idprestador = m.idprestador
    LEFT JOIN cuotas_mv v ON v.idprestamo = m.idprestamo AND v.idcuota = m.idcuota
        AND v.prestador = ent.descripcion AND v.fechageneracion = e.fechageneracion
        AND v.periodohaber = e.periodohaber AND v.tipo_prestamo = e.tipo_prestamo
    LEFT JOIN mp_unicas d ON d.id_lista = e.id_lista AND d.id_item = m.idpresentacionmensualenvreg
        AND d.idprestador = m.idprestador AND d.idprestamo = m.idprestamo AND d.idcuota = m.idcuota AND d.orden = 1
    LEFT JOIN prestaprod.prestamo po ON po.idprestador = m.idprestador AND po.idprestamo = m.idprestamo
    LEFT JOIN prestaprod.tablaprestamo t ON t.idtablaprestamo = po.idtablaprestamo
    LEFT JOIN prestaprod.tipotablaprestamo tt ON tt.idtipotablaprestamo = t.idtipotabla
    LEFT JOIN prestaprod.persona per ON per.idpersona = NVL(m.idpersona, po.idpersona)
        AND per.iddocumento_tipo = 1
    LEFT JOIN prestaprod.persona titular ON titular.idpersona = po.idpersona AND titular.iddocumento_tipo = 1
    CROSS JOIN parametros p
    WHERE (p.prestador_id IS NULL OR m.idprestador = p.prestador_id)
      AND (UPPER(TRIM(m.descripcion)) = 'OK' OR (TRIM(m.descripcion) IS NULL AND d.importe IS NOT NULL))
), reporte AS (
    SELECT /*+ materialize */ filas.*
    FROM (SELECT * FROM bna UNION ALL SELECT * FROM mp) filas
), grupos AS (
    SELECT fuente_cobro, id_lista, id_cobro, id_grupo, idprestador, idprestamo, idcuota, periodo_cuota,
           canal_imputacion, idtipoprestamo, fechageneracion, fecha_recepcion, id_cobro_bna_contable, recargo,
           COUNT(*) AS cantidad, SUM(importe_respuesta) AS importe_grupo,
           SUM(NVL(cuota_social, 0)) AS cuota_social,
           COUNT(CASE WHEN importe_cobrado = importe_respuesta
                      AND NVL(cuota_social, 0) BETWEEN 0 AND importe_cobrado THEN 1 END) AS registros_desglosables
    FROM reporte
    WHERE estado_lote = 2 AND fecha_recepcion IS NOT NULL
    GROUP BY fuente_cobro, id_lista, id_cobro, id_grupo, idprestador, idprestamo, idcuota, periodo_cuota,
             canal_imputacion, idtipoprestamo, fechageneracion, fecha_recepcion, id_cobro_bna_contable, recargo
), candidatas AS (
    -- Sin enlace directo de respuesta a asiento, sólo se conservan coincidencias unívocas.
    SELECT r.fuente_cobro, r.id_lista, r.id_cobro, r.id_grupo, r.cantidad, r.importe_grupo,
           r.registros_desglosables, r.cuota_social AS cuota_social_grupo, d.importe AS importe_detalle,
           d.idcobro AS id_cobro_contable, d.idcobroreg AS id_registro_contable,
           m.idprestamoctacte, m.fechamovimiento, m.importe AS importe_aplicado,
           m.idprestador, m.idprestamo, m.idcuota, d.periodohaber, d.numerodescuento,
           CASE WHEN TRUNC(d.fechaultact) = TRUNC(m.fechamovimiento)
                THEN d.fechaultact END AS fecha_aplicacion,
           COUNT(*) OVER (PARTITION BY r.fuente_cobro, r.id_lista, r.id_cobro, r.id_grupo) AS movimientos,
           COUNT(*) OVER (PARTITION BY m.idprestamoctacte) AS respuestas
    FROM grupos r
    JOIN prestaprod.cobrodetalle d ON d.periodohaber = r.periodo_cuota
        AND d.idprestador = r.idprestador AND d.idprestamo = r.idprestamo
        AND d.importe IN (r.importe_grupo, r.importe_grupo - r.cuota_social)
        AND d.idestadocobro IN (2, 9)
    JOIN prestaprod.cobro c ON c.idcobro = d.idcobro AND c.idtipocobro = 1
        AND c.idcanal = r.canal_imputacion AND c.idtipoprestamo = r.idtipoprestamo
    JOIN prestaprod.prestamocuentacorriente m ON m.idcobro = d.idcobro AND m.idcobroreg = d.idcobroreg
        AND m.idprestador = r.idprestador AND m.idprestamo = r.idprestamo AND m.idcuota = r.idcuota
        AND m.idtipomovimiento = 2 AND m.idestadoctacte = 1
        -- ImputarCobroEnteAjuste descuenta RECARGO antes de grabar importe y ajuste.
        AND (ROUND(m.importe + NVL(m.ajuste, 0), 2) = ROUND(d.importe, 2)
             OR (r.recargo > 0 AND ROUND(m.importe + NVL(m.ajuste, 0), 2) =
                  ROUND(d.importe / NULLIF(1 + r.recargo, 0), 2)))
    WHERE m.fechamovimiento >= TRUNC(r.fechageneracion)
      AND m.fechamovimiento >= TRUNC(c.fecharecepcion)
      AND (
          (m.fechamovimiento >= TRUNC(r.fecha_recepcion) AND m.fechamovimiento < TRUNC(c.fecharecepcion) + 1)
          -- Cuando el lote BNA conserva el ID exacto, corroborar una aplicación posterior contra el detalle.
          OR (r.id_cobro_bna_contable = d.idcobro AND TRUNC(m.fechamovimiento) = TRUNC(d.fechaultact))
      )
), aplicadas AS (
    SELECT /*+ materialize */ a.*
    FROM candidatas a
    WHERE a.movimientos = 1 AND a.respuestas = 1
), origen_factura AS (
    -- La factura identifica el detalle de cobro, que puede tener varios movimientos.
    SELECT /*+ materialize */ pares.*
    FROM (
        SELECT claves.*,
               COUNT(*) OVER (PARTITION BY fuente_cobro, id_lista, id_cobro, id_grupo) AS origenes,
               COUNT(*) OVER (PARTITION BY id_cobro_contable, id_registro_contable) AS grupos_cobro
        FROM (
            SELECT fuente_cobro, id_lista, id_cobro, id_grupo, id_cobro_contable, id_registro_contable,
                   CASE WHEN MIN(fechamovimiento) = MAX(fechamovimiento)
                        THEN MIN(fechamovimiento) END AS fecha_movimiento_verificada
            FROM candidatas
            GROUP BY fuente_cobro, id_lista, id_cobro, id_grupo, id_cobro_contable, id_registro_contable
        ) claves
    ) pares
    WHERE pares.origenes = 1 AND pares.grupos_cobro = 1
), comprobantes AS (
    -- La cabecera fiscal y el origen comparten IDFACTURA.
    SELECT /*+ materialize */ fo.idcobro, fo.idcobroreg, fo.comprobante_afip,
           CASE WHEN f.puntoventa > 0 AND TRIM(f.cae) IS NOT NULL
                     AND fo.comprobante_afip > 0
                     AND fo.comprobante_afip BETWEEN f.comp_desde AND f.comp_hasta
                THEN LPAD(TO_CHAR(f.puntoventa), 5, '0') || '-' ||
                     LPAD(TO_CHAR(fo.comprobante_afip), 8, '0') END AS numero,
           tc.descripcion AS tipo_comprobante,
           f.idfactura
    FROM origen_factura claves
    JOIN prestaprod.sc_fe_factura_origen fo
      ON fo.idcobro = claves.id_cobro_contable AND fo.idcobroreg = claves.id_registro_contable
    LEFT JOIN prestaprod.sc_fe_factura f ON f.idfactura = fo.idfactura
    LEFT JOIN prestaprod.sc_fe_tipocomprobante tc ON tc.idtipocomprobante = f.idtipocomprobante
), facturas AS (
    -- Resolver una vez por detalle contable, incluso si varias respuestas comparten asiento.
    SELECT /*+ materialize */ fo.idcobro, fo.idcobroreg,
           CASE COUNT(DISTINCT CASE WHEN fo.comprobante_afip <> -1 THEN fo.comprobante_afip END)
               WHEN 0 THEN NULL
               WHEN 1 THEN TO_CHAR(MIN(CASE WHEN fo.comprobante_afip <> -1 THEN fo.comprobante_afip END))
               ELSE TO_CHAR(COUNT(DISTINCT CASE WHEN fo.comprobante_afip <> -1 THEN fo.comprobante_afip END)) || ' comprobantes'
           END AS comprobante_afip,
           CASE COUNT(DISTINCT CASE WHEN fo.numero IS NOT NULL THEN fo.idfactura END)
               WHEN 0 THEN NULL
               WHEN 1 THEN MAX(fo.numero)
               ELSE TO_CHAR(COUNT(DISTINCT CASE WHEN fo.numero IS NOT NULL THEN fo.idfactura END)) || ' comprobantes'
           END AS numero_comprobante,
           CASE WHEN COUNT(DISTINCT CASE WHEN fo.numero IS NOT NULL THEN fo.idfactura END) = 1
                THEN MAX(CASE WHEN fo.numero IS NOT NULL THEN fo.tipo_comprobante END) END AS tipo_comprobante
    FROM comprobantes fo
    GROUP BY fo.idcobro, fo.idcobroreg
), facturas_mp_candidatas AS (
    -- La factura puede conservar el origen MP o el detalle contable aunque no se haya conciliado el asiento.
    SELECT r.id_lista, r.id_cobro, r.id_registro, fo.idfactura, f.puntoventa,
           CASE WHEN fo.comprobante_afip > 0 AND fo.comprobante_afip BETWEEN f.comp_desde AND f.comp_hasta
                THEN fo.comprobante_afip ELSE f.comp_desde END AS comprobante_afip,
           tc.descripcion AS tipo_comprobante,
           COUNT(*) OVER (PARTITION BY r.id_lista, r.id_cobro, r.id_registro) AS por_registro,
           COUNT(*) OVER (PARTITION BY fo.idfactura) AS por_factura
    FROM reporte r
    JOIN prestaprod.sc_fe_factura_origen fo ON fo.idprestador = r.idprestador AND fo.idprestamo = r.idprestamo
    JOIN prestaprod.sc_fe_factura f ON f.idfactura = fo.idfactura
    JOIN prestaprod.sc_fe_tipocomprobante tc ON tc.idtipocomprobante = f.idtipocomprobante
    WHERE r.fuente_cobro = 'MP' AND UPPER(r.codigo_respuesta) = 'OK'
      AND f.comp_fecha >= TRUNC(r.fecha_recepcion)
      AND f.comp_fecha < ADD_MONTHS(TRUNC(r.fecha_recepcion, 'MM'), 1)
      AND f.documentonro = CASE WHEN REGEXP_LIKE(TRIM(r.dni), '^[0-9]{1,11}$')
                               THEN TO_NUMBER(TRIM(r.dni)) END
      AND ROUND(f.importetotal, 2) = ROUND(r.importe_cobrado, 2)
      AND f.puntoventa > 0 AND TRIM(f.cae) IS NOT NULL
      AND (fo.comprobante_afip > 0 AND fo.comprobante_afip BETWEEN f.comp_desde AND f.comp_hasta
           OR (f.comp_desde > 0 AND f.comp_desde = f.comp_hasta))
      AND UPPER(TRIM(tc.descripcion)) LIKE 'FACTURA %'
      AND (
          (fo.idpresentacionmensualenv = r.id_lista AND fo.idcobromp = r.id_cobro)
          OR EXISTS (
              SELECT 1
              FROM prestaprod.cobrodetalle d
              JOIN prestaprod.prestamocuentacorriente m
                ON m.idcobro = d.idcobro AND m.idcobroreg = d.idcobroreg
              WHERE d.idcobro = fo.idcobro AND d.idcobroreg = fo.idcobroreg
                AND d.idprestador = r.idprestador AND d.idprestamo = r.idprestamo
                AND d.periodohaber = r.periodo_cuota
                AND m.idprestador = r.idprestador AND m.idprestamo = r.idprestamo AND m.idcuota = r.idcuota
                AND m.idtipomovimiento = 2 AND m.idestadoctacte = 1
                AND m.fechamovimiento >= TRUNC(r.fechageneracion)
                AND m.fechamovimiento < TRUNC(f.comp_fecha) + 1
          )
      )
), facturas_mp AS (
    SELECT mp.*, LPAD(TO_CHAR(mp.puntoventa), 5, '0') || '-' ||
                 LPAD(TO_CHAR(mp.comprobante_afip), 8, '0') AS numero
    FROM facturas_mp_candidatas mp
    WHERE mp.por_registro = 1 AND mp.por_factura = 1
      AND NOT EXISTS (SELECT 1 FROM comprobantes c WHERE c.idfactura = mp.idfactura)
), impagos_mes AS (
    -- El impago guarda su propio cobro, no el identificador del pago original.
    -- Se busca el movimiento de la misma cuota y se descartan orígenes múltiples,
    -- incluso si los otros pagos quedaron fuera de los filtros del reporte.
    SELECT a.idprestamoctacte AS id_pago, a.importe_aplicado,
           i.fechamovimiento, i.importe,
           CASE WHEN ROUND(i.importe, 2) <= ROUND(a.importe_aplicado, 2) AND NOT EXISTS (
               SELECT 1
               FROM prestaprod.prestamocuentacorriente otro
               LEFT JOIN prestaprod.cobrodetalle od ON od.idcobro = otro.idcobro AND od.idcobroreg = otro.idcobroreg
               WHERE otro.idprestador = i.idprestador AND otro.idprestamo = i.idprestamo AND otro.idcuota = i.idcuota
                 AND otro.idtipomovimiento IN (2, 5) AND otro.idestadoctacte = 1
                 AND otro.idprestamoctacte <> a.idprestamoctacte
                 AND (otro.fechamovimiento < i.fechamovimiento OR
                      (otro.fechamovimiento = i.fechamovimiento AND otro.idprestamoctacte < i.idprestamoctacte))
                 AND (od.periodohaber = di.periodohaber OR od.periodohaber IS NULL)
                 AND (od.numerodescuento = di.numerodescuento OR od.numerodescuento IS NULL OR di.numerodescuento IS NULL)
                 AND ROUND(otro.importe, 2) >= ROUND(i.importe, 2)
           ) THEN 1 ELSE 0 END AS atribuible
    FROM aplicadas a
    JOIN prestaprod.prestamocuentacorriente i
      ON i.idprestador = a.idprestador AND i.idprestamo = a.idprestamo AND i.idcuota = a.idcuota
     AND i.idtipomovimiento = 4 AND i.idestadoctacte = 1
     AND (i.fechamovimiento > a.fechamovimiento OR
          (i.fechamovimiento = a.fechamovimiento AND i.idprestamoctacte > a.idprestamoctacte))
     AND i.fechamovimiento < ADD_MONTHS(TRUNC(a.fechamovimiento, 'MM'), 1)
     AND ROUND(i.importe, 2) > 0
    JOIN prestaprod.cobrodetalle di ON di.idcobro = i.idcobro AND di.idcobroreg = i.idcobroreg
     AND di.periodohaber = a.periodohaber
     AND (di.numerodescuento = a.numerodescuento OR di.numerodescuento IS NULL OR a.numerodescuento IS NULL)
), reversiones_por_pago AS (
    SELECT id_pago, COUNT(*) AS reversiones_mes,
           MIN(fechamovimiento) AS primera_reversion_mes,
           MAX(fechamovimiento) AS ultima_reversion_mes,
           CASE WHEN SUM(CASE WHEN atribuible = 1 THEN ROUND(importe, 2) ELSE 0 END) <= ROUND(MAX(importe_aplicado), 2)
                THEN SUM(CASE WHEN atribuible = 1 THEN ROUND(importe, 2) END) END AS importe_revertido_mes,
           CASE WHEN SUM(CASE WHEN atribuible = 1 THEN ROUND(importe, 2) ELSE 0 END) > ROUND(MAX(importe_aplicado), 2)
                THEN COUNT(*) ELSE COUNT(*) - SUM(atribuible) END AS reversiones_sin_atribuir
    FROM impagos_mes
    GROUP BY id_pago
)
SELECT r.fuente_cobro, r.banco, r.fuente_cobro || ' / ' || r.banco || ' - ' || TO_CHAR(r.id_lista) AS lista_cobro,
       r.id_lista, r.importe_cobrado, r.id_cobro, r.id_registro, r.idprestamo, r.idcuota,
       r.periodohaber, r.fechageneracion, r.tipo_prestamo,
       a.fecha_aplicacion, r.numero_cuenta, r.tipo_producto,
       r.plan_producto,
       CASE WHEN a.cantidad = 1 THEN a.importe_aplicado
            WHEN a.importe_aplicado = a.importe_grupo THEN r.importe_respuesta
       END AS importe_aplicado,
       r.dni, COALESCE(a.fechamovimiento, o.fecha_movimiento_verificada) AS fecha_movimiento,
       a.idprestamoctacte AS id_movimiento, a.importe_aplicado AS importe_movimiento,
       r.estado_lote, CASE WHEN a.idprestamoctacte IS NOT NULL THEN NVL(rv.reversiones_mes, 0) END AS reversiones_mes,
       rv.primera_reversion_mes, rv.ultima_reversion_mes, rv.importe_revertido_mes,
       CASE WHEN a.idprestamoctacte IS NOT NULL THEN NVL(rv.reversiones_sin_atribuir, 0) END AS reversiones_sin_atribuir,
       r.idprestador,
       -- El cobro contable permite verificar el descuento antes de repartirlo entre respuestas.
       CASE WHEN a.registros_desglosables = a.cantidad THEN
            CASE WHEN a.importe_detalle < a.importe_grupo THEN NVL(r.cuota_social, 0)
                 WHEN a.importe_detalle = a.importe_grupo AND a.cuota_social_grupo = 0 THEN 0 END
       END AS cuota_social_verificada,
       COALESCE(f.comprobante_afip, CASE WHEN fmp.idfactura IS NOT NULL THEN TO_CHAR(fmp.comprobante_afip) END,
                'no encontrado') AS comprobante_afip,
       NVL(TRIM(ent.descripcion), TO_CHAR(r.idprestador)) AS prestador,
       r.codigo_respuesta, r.estado_presentacion, r.motivo_respuesta, r.fecha_recepcion,
       CASE WHEN f.comprobante_afip IS NOT NULL THEN 'Con comprobante vinculado'
            WHEN fmp.idfactura IS NOT NULL THEN 'Con comprobante vinculado'
            WHEN o.id_cobro_contable IS NULL THEN 'Cobro contable sin identificar'
            WHEN f.idcobro IS NULL THEN 'Clave contable sin coincidencia en SC_FE_FACTURA_ORIGEN'
            ELSE 'Registro de facturación sin comprobante válido' END AS estado_facturacion,
       o.id_cobro_contable, o.id_registro_contable,
       CASE WHEN f.comprobante_afip IS NOT NULL THEN f.numero_comprobante ELSE fmp.numero END AS numero_comprobante,
       CASE WHEN f.comprobante_afip IS NOT NULL THEN f.tipo_comprobante ELSE fmp.tipo_comprobante END AS tipo_comprobante
FROM reporte r
LEFT JOIN aplicadas a ON a.fuente_cobro = r.fuente_cobro AND a.id_lista = r.id_lista
    AND a.id_cobro = r.id_cobro AND a.id_grupo = r.id_grupo
LEFT JOIN origen_factura o ON o.fuente_cobro = r.fuente_cobro AND o.id_lista = r.id_lista
    AND o.id_cobro = r.id_cobro AND o.id_grupo = r.id_grupo
LEFT JOIN facturas f ON f.idcobro = o.id_cobro_contable AND f.idcobroreg = o.id_registro_contable
LEFT JOIN facturas_mp fmp ON r.fuente_cobro = 'MP' AND fmp.id_lista = r.id_lista
    AND fmp.id_cobro = r.id_cobro AND fmp.id_registro = r.id_registro
LEFT JOIN reversiones_por_pago rv ON rv.id_pago = a.idprestamoctacte
LEFT JOIN prestaprod.prestador ent ON ent.idprestador = r.idprestador
CROSS JOIN parametros p
WHERE (p.lista IS NULL OR r.fuente_cobro || ' / ' || r.banco || ' - ' || TO_CHAR(r.id_lista) = p.lista)
  AND (p.prestador_id IS NULL OR r.idprestador = p.prestador_id)
ORDER BY r.banco, r.id_lista, r.fechageneracion, r.id_cobro, r.id_registro
