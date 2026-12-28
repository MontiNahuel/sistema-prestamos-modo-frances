-- Mismo universo que LiquidaciondeCobranzas del sistema anterior.
WITH cartera AS (
    SELECT ocp.idprestador, ocp.idprestamo, toc.descripcion AS tipo_operacion,
           prop.descripcion AS propietario
    FROM prestaprod.operacioncarteraprestamo ocp
    JOIN prestaprod.operacioncartera oc ON oc.idoperacioncartera = ocp.idoperacioncartera
    JOIN prestaprod.tipooperacioncartera toc ON toc.idtipooperacioncartera = oc.idtipooperacioncartera
    JOIN prestaprod.propietariocartera prop ON prop.idpropietariocartera = oc.idpropietariocartera
), movimientos AS (
    SELECT m.idprestador, m.idprestamo, m.idcuota, m.idcobro, m.idcobroreg,
           m.idprestamoctacte, m.fechamovimiento, m.importe, m.capital, m.interes,
           m.iva, m.ajuste, m.recargoadm, tm.descripcion AS movimiento,
           pr.descripcion AS prestador, ca.descripcion AS canal,
           TRIM(c.periodo_haber) AS periodo_lote, TRIM(pc.periodohaber) AS haber_cuota,
           pc.importecuota, tc.descripcion AS tipo_cobro, tp.descripcion AS tipo_prestamo,
           per.apellido, per.nombre, per.documento_nro,
           CASE pc.idestadopropietariocuota WHEN 1 THEN 'NINGUNA' ELSE caa.tipo_operacion END AS tipo_operacion,
           CASE pc.idestadopropietariocuota WHEN 1 THEN 'NO VENDIDO' ELSE caa.propietario END AS propietario
    FROM prestaprod.cobro c
    JOIN prestaprod.cobrodetalle d ON d.idcobro = c.idcobro
    JOIN prestaprod.prestamocuentacorriente m ON m.idcobro = d.idcobro AND m.idcobroreg = d.idcobroreg
    JOIN prestaprod.prestamocuotas pc ON pc.idprestador = m.idprestador
        AND pc.idprestamo = m.idprestamo AND pc.idcuota = m.idcuota
    JOIN prestaprod.prestador pr ON pr.idprestador = pc.idprestador
    JOIN prestaprod.prestamo p ON p.idprestador = pc.idprestador AND p.idprestamo = pc.idprestamo
    JOIN prestaprod.tipoente te ON te.idtipoprestamo = p.idtipoprestamo AND te.idtipoente = p.idtipoente
    JOIN prestaprod.persona per ON per.idpersona = p.idpersona
    JOIN prestaprod.canal ca ON ca.idcanal = c.idcanal
    LEFT JOIN cartera caa ON pc.idestadopropietariocuota = 2
        AND caa.idprestador = m.idprestador AND caa.idprestamo = m.idprestamo
    LEFT JOIN prestaprod.tipomovimiento tm ON tm.idtipomovimiento = m.idtipomovimiento
    LEFT JOIN prestaprod.tipocobro tc ON tc.idtipocobro = c.idtipocobro
    LEFT JOIN prestaprod.tipoprestamo tp ON tp.idtipoprestamo = c.idtipoprestamo
    WHERE (pc.idestadopropietariocuota = 1 OR
           (pc.idestadopropietariocuota = 2 AND caa.idprestamo IS NOT NULL))
      AND (:periodo_haber IS NULL OR c.periodo_haber = :periodo_haber)
      AND (:movimiento_desde IS NULL OR m.fechamovimiento >= :movimiento_desde)
      AND (:movimiento_hasta IS NULL OR m.fechamovimiento < CAST(:movimiento_hasta AS DATE) + 1)
      AND (:tipo_prestamo IS NULL OR tp.descripcion = :tipo_prestamo)
      AND (:banco_id IS NULL OR c.idcanal = :banco_id)
      AND (:prestador_id IS NULL OR m.idprestador = :prestador_id)
      AND (:tipo_cobro_id IS NULL OR c.idtipocobro = :tipo_cobro_id)
      AND (:estado_cuota IS NULL OR pc.idestadopropietariocuota = :estado_cuota)
), filas AS (
    -- En la opción Todos, el UNION del informe viejo elimina las filas repetidas.
    SELECT m.*, ROW_NUMBER() OVER (
        PARTITION BY prestador, canal, idprestamo, idcuota, haber_cuota, importe, fechamovimiento,
            tipo_operacion, propietario, importecuota, capital, interes, iva, recargoadm, ajuste,
            idcobroreg, apellido, nombre, documento_nro
        ORDER BY idprestamoctacte, idcobro
    ) AS posicion
    FROM movimientos m
)
SELECT movimiento, canal, 'Cobro #' || TO_CHAR(idcobro) AS lista_cobro,
       idcobro, ROUND(importe, 2), idcobro, idcobroreg, idprestamo, idcuota, haber_cuota,
       NULL, tipo_prestamo, NULL, NULL, NULL, NULL, ROUND(importe, 2),
       TRIM(TO_CHAR(documento_nro)), fechamovimiento, idprestamoctacte, ROUND(importe, 2),
       NULL, NULL, NULL, NULL, NULL, NULL, idprestador, NULL,
       tipo_cobro, capital, interes, iva, ajuste, recargoadm,
       prestador, periodo_lote, importecuota, tipo_operacion, propietario, apellido, nombre
FROM filas
WHERE :estado_cuota IS NOT NULL OR posicion = 1
ORDER BY fechamovimiento DESC, idprestamoctacte DESC, propietario, tipo_operacion
