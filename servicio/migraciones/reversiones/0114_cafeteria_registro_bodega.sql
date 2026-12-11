-- Reversión de 0114_cafeteria_registro_bodega. Se ejecuta a mano, en una transacción, solo con aprobación
-- y respaldo previo: borra el registro de bodega. El runner no lee esta carpeta.
DROP TABLE IF EXISTS pedidos_compras_recibidos;
DROP TABLE IF EXISTS bodega_movimientos;
ALTER TABLE insumos DROP COLUMN IF EXISTS se_guarda_en_bodega;
DELETE FROM schema_migrations WHERE version = '0114_cafeteria_registro_bodega';
