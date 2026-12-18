-- Reversión de 0137_carta_comercial_variantes. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden categorías comerciales, variantes y snapshots de revisión.
ALTER TABLE lineas_cuenta DROP COLUMN IF EXISTS variante_id;
DROP TABLE IF EXISTS catalogo_revision_variantes;
DROP TABLE IF EXISTS producto_variantes;
ALTER TABLE productos_venta DROP CONSTRAINT IF EXISTS productos_venta_categoria_comercial_fk;
DROP INDEX IF EXISTS productos_venta_externo_id_uq;
ALTER TABLE productos_venta
    DROP COLUMN IF EXISTS externo_id,
    DROP COLUMN IF EXISTS categoria_comercial_id,
    DROP COLUMN IF EXISTS orden,
    DROP COLUMN IF EXISTS nota,
    DROP COLUMN IF EXISTS descripcion;
DROP TABLE IF EXISTS carta_categorias;
DELETE FROM schema_migrations WHERE version = '0137_carta_comercial_variantes';
