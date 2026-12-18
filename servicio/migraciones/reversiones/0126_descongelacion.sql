-- Reversión de 0126_descongelacion. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierde el historial de descongelaciones y de condiciones de guardado de los lotes (todo vuelve a
-- «ambiente»); el kardex, los lotes y sus saldos no cambian.
DROP TABLE descongelaciones;
DROP TABLE lote_condiciones;
DELETE FROM schema_migrations WHERE version = '0126_descongelacion';
