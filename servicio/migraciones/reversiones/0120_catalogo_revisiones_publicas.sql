-- Reversión de 0120_catalogo_revisiones_publicas. Se ejecuta a mano, en una transacción, solo con aprobación y
-- respaldo previo. El runner no lee esta carpeta. Se pierde el historial de revisiones públicas; la carta
-- operativa, las versiones de producto y las ventas no cambian. La API pública quedaría sin fuente.
DROP TABLE catalogo_revision_items;
DROP TABLE catalogo_revisiones;
DELETE FROM schema_migrations WHERE version = '0120_catalogo_revisiones_publicas';
