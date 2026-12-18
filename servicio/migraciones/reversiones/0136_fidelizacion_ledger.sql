-- Reversión de 0136_fidelizacion_ledger. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden socios, ledger de puntos y ensayos de migración de fidelización.
DROP TABLE fidelizacion_migraciones;
DROP TABLE fidelizacion_movimientos;
DROP TABLE fidelizacion_socios;
DELETE FROM schema_migrations WHERE version = '0136_fidelizacion_ledger';
