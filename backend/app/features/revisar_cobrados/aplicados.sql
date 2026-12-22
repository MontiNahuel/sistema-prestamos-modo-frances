-- Un asiento por movimiento de pago en la cuenta corriente de prestamos.
SELECT tm.descripcion AS fuente_cobro, ca.descripcion AS banco,
       CASE WHEN m.idcobro IS NOT NULL THEN 'Cobro #' || TO_CHAR(m.idcobro)
            ELSE 'Sin lote de cobro' END AS lista_cobro,
       m.idcobro AS id_lista, ROUND(m.importe, 2) AS importe_cobrado,
       m.idcobro AS id_cobro, m.idcobroreg AS id_registro, m.idprestamo, m.idcuota,
       COALESCE(TRIM(d.periodohaber), TRIM(c.periodo_haber)) AS periodohaber,
       NULL AS fechageneracion, tp.descripcion AS tipo_prestamo,
       NULL AS fecha_aplicacion, NULL AS numero_cuenta,
       tt.descripcion AS tipo_producto, t.descripcion AS plan_producto,
       ROUND(m.importe, 2) AS importe_aplicado,
       TRIM(TO_CHAR(per.documento_nro)) AS dni, m.fechamovimiento AS fecha_movimiento,
       m.idprestamoctacte AS id_movimiento, ROUND(m.importe, 2) AS importe_movimiento,
       NULL AS estado_lote, NULL AS reversiones_mes,
       NULL AS primera_reversion_mes, NULL AS ultima_reversion_mes,
       NULL AS importe_revertido_mes, NULL AS reversiones_sin_atribuir,
       m.idprestador, NULL AS cuota_social_verificada,
       tc.descripcion AS tipo_cobro, m.capital, m.interes, m.iva, m.ajuste, m.recargoadm
FROM prestaprod.prestamocuentacorriente m
JOIN prestaprod.tipomovimiento tm ON tm.idtipomovimiento = m.idtipomovimiento
LEFT JOIN prestaprod.cobro c ON c.idcobro = m.idcobro
LEFT JOIN prestaprod.cobrodetalle d ON d.idcobro = m.idcobro AND d.idcobroreg = m.idcobroreg
LEFT JOIN prestaprod.tipocobro tc ON tc.idtipocobro = c.idtipocobro
LEFT JOIN prestaprod.canal ca ON ca.idcanal = c.idcanal
LEFT JOIN prestaprod.prestamo p ON p.idprestador = m.idprestador AND p.idprestamo = m.idprestamo
LEFT JOIN prestaprod.persona per ON per.idpersona = p.idpersona
LEFT JOIN prestaprod.tipoprestamo tp ON tp.idtipoprestamo = COALESCE(p.idtipoprestamo, c.idtipoprestamo)
LEFT JOIN prestaprod.tablaprestamo t ON t.idtablaprestamo = p.idtablaprestamo
LEFT JOIN prestaprod.tipotablaprestamo tt ON tt.idtipotablaprestamo = t.idtipotabla
WHERE m.idtipomovimiento IN (2, 5) AND m.idestadoctacte = 1 AND m.importe > 0
  AND m.fechamovimiento >= :movimiento_desde
  AND m.fechamovimiento < CAST(:movimiento_hasta AS DATE) + 1
  AND (:periodo_haber IS NULL OR COALESCE(TRIM(d.periodohaber), TRIM(c.periodo_haber)) = :periodo_haber)
  AND (:tipo_prestamo IS NULL OR tp.descripcion = :tipo_prestamo)
  AND (:banco_id IS NULL OR c.idcanal = :banco_id)
ORDER BY m.fechamovimiento DESC, m.idprestamoctacte DESC
