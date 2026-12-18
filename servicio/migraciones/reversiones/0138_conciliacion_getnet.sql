-- Reversión de 0138_conciliacion_getnet. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden los lotes simulados, las transacciones Getnet conciliadas y las decisiones; los pagos, los
-- movimientos de caja y el cierre de turnos no cambian. Se borran en orden inverso de dependencia.
DROP TABLE getnet_decisiones;
DROP TABLE getnet_transacciones;
DROP TABLE getnet_lotes;
DELETE FROM schema_migrations WHERE version = '0138_conciliacion_getnet';
