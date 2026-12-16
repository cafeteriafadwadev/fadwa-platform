-- Reversión de 0122_mesas_qr. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden los QR emitidos y los PIN (hay que reimprimirlos); los pedidos y cuentas no cambian.
-- Antes de revertir hay que volver al contrato 0.3.x o los pedidos con mesa quedarían sin validación.
DROP TABLE mesas_qr;
DELETE FROM schema_migrations WHERE version = '0122_mesas_qr';
