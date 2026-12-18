-- Reversión de 0139_documento_venta. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden los documentos de venta simulados y sus eventos; pagos, cuentas y kardex no cambian.
-- Los documentos eran simulados y no válidos tributariamente, así que no hay obligación tributaria que respaldar.
DROP TRIGGER IF EXISTS documento_venta_eventos_inmutables ON documento_venta_eventos;
DROP TABLE documento_venta_eventos;
DROP TABLE documentos_venta;
DELETE FROM schema_migrations WHERE version = '0139_documento_venta';
