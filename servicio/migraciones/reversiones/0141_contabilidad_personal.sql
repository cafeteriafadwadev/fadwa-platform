-- Reversión de 0141_contabilidad_personal. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden los lotes de exportación contable simulados con su conciliación, los turnos de personal, las
-- remuneraciones estimadas y las planillas simuladas; ningún dato de ventas, caja, pagos ni facturas cambia.
DROP TABLE planillas_previred_simuladas;
DROP TABLE remuneraciones_simuladas;
DROP TABLE personal_turnos;
DROP FUNCTION personal_no_borrar();
DROP TABLE exportacion_items;
DROP TABLE exportaciones_contables;
DELETE FROM schema_migrations WHERE version = '0141_contabilidad_personal';
