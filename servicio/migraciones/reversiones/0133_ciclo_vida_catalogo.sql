-- Reversión de 0133_ciclo_vida_catalogo. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden las propuestas y eventos de ciclo de vida y la clasificación temporal/discontinuado.
-- Los productos, insumos, ventas, facturas y kardex históricos no cambian.
DROP TABLE catalogo_ciclo_vida_eventos;
DROP TABLE catalogo_ciclo_vida_propuestas;
ALTER TABLE insumos DROP COLUMN clasificacion;
ALTER TABLE productos_venta DROP COLUMN clasificacion, DROP COLUMN activo;
DELETE FROM schema_migrations WHERE version = '0133_ciclo_vida_catalogo';
