-- Reversión de 0135_custodia_conciliacion. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden los registros de conciliación bancaria; los retiros y depósitos no cambian.
DROP TABLE custodia_conciliaciones;
DELETE FROM schema_migrations WHERE version = '0135_custodia_conciliacion';
