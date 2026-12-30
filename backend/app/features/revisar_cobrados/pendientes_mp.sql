WITH listas AS (
    SELECT /*+ materialize */ e.idpresentacionmensualenv,
           'MP / ' || NVL(c.descripcion, 'MP') || ' - ' || TO_CHAR(e.idpresentacionmensualenv) AS lista,
           e.periodohaber, e.fechageneracion, tp.descripcion AS tipo_prestamo
    FROM prestaprod.mp_presentacionmensualenvio e
    JOIN prestaprod.tipoprestamo tp ON tp.idtipoprestamo = e.idtipoprestamo
    LEFT JOIN prestaprod.mp_canalcobro c ON c.idcanalcobro = e.idcanalcobrosalida
    WHERE (:banco_id IS NULL OR e.idcanalcobrosalida = :banco_id)
      AND (:periodo_haber IS NULL OR e.periodohaber = :periodo_haber)
      AND (:tipo_prestamo IS NULL OR tp.descripcion = :tipo_prestamo)
      AND (CAST(:fecha_desde AS DATE) IS NULL OR e.fechageneracion >= TRUNC(CAST(:fecha_desde AS DATE)))
      AND (CAST(:fecha_hasta AS DATE) IS NULL OR e.fechageneracion < TRUNC(CAST(:fecha_hasta AS DATE)) + 1)
), respuestas AS (
    SELECT e.idpresentacionmensualenv, COUNT(*) AS registros,
           COUNT(CASE WHEN h.idestadocobromp = 1 THEN 1 END) AS leidos,
           COUNT(CASE WHEN h.idestadocobromp = 2 THEN 1 END) AS procesados,
           COUNT(CASE WHEN UPPER(TRIM(d.coderror)) = 'OK' THEN 1 END) AS ok
    FROM listas e
    JOIN prestaprod.cobrompdetalle d ON d.idpresentacionmensualenv = e.idpresentacionmensualenv
    LEFT JOIN prestaprod.cobromp h ON h.idcobromp = d.idcobromp
    GROUP BY e.idpresentacionmensualenv
)
SELECT e.lista, e.periodohaber, e.fechageneracion, m.idpresentacionmensualenvreg AS id_registro,
       m.idprestamo, m.idcuota, e.tipo_prestamo,
       TRIM(CAST(per.documento_nro AS VARCHAR2(32))) AS dni,
       CASE WHEN REGEXP_LIKE(TRIM(m.idnumerodescuento), '^[0-9]{22}$')
            THEN TRIM(m.idnumerodescuento) END AS numero_cuenta,
       TRIM(tt.descripcion) AS tipo_producto, TRIM(t.descripcion) AS plan_producto,
       NVL(m.importe_ajust, 0) AS importe_presentado,
       CASE WHEN r.registros IS NULL THEN 'Sin respuesta vinculada'
            WHEN r.leidos = r.registros THEN 'Respuesta leída, pendiente de imputación'
            WHEN r.leidos > 0 THEN 'Hay respuestas pendientes de procesar'
            WHEN r.procesados = r.registros AND r.ok = 0 THEN 'Respuesta procesada sin registros OK'
            WHEN r.procesados > 0 THEN 'Respuesta procesada, revisar detalle'
            ELSE 'Estado de respuesta sin verificar' END AS estado_respuesta,
       TRIM(m.descripcion) AS resultado_presentacion
FROM listas e
JOIN prestaprod.mp_presentacionmensual m ON m.idpresentacionmensualenv = e.idpresentacionmensualenv
LEFT JOIN respuestas r ON r.idpresentacionmensualenv = e.idpresentacionmensualenv
LEFT JOIN prestaprod.prestamo po ON po.idprestador = m.idprestador AND po.idprestamo = m.idprestamo
LEFT JOIN prestaprod.tablaprestamo t ON t.idtablaprestamo = po.idtablaprestamo
LEFT JOIN prestaprod.tipotablaprestamo tt ON tt.idtipotablaprestamo = t.idtipotabla
LEFT JOIN prestaprod.persona per ON per.idpersona = NVL(m.idpersona, po.idpersona) AND per.iddocumento_tipo = 1
WHERE (NULLIF(TRIM(m.descripcion), '') IS NULL
       OR (:incluir_con_respuesta = 1 AND UPPER(TRIM(m.descripcion)) <> 'OK'))
  AND (:prestador_id IS NULL OR m.idprestador = :prestador_id)
ORDER BY e.fechageneracion, e.idpresentacionmensualenv, m.idpresentacionmensualenvreg
