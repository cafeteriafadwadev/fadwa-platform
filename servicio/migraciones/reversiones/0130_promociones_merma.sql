-- Reversión de 0130_promociones_merma. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden las políticas de margen, las propuestas, sus lotes, ítems y eventos de aprobación. La carta,
-- los precios, los lotes y el kardex no cambian. Los triggers de solo inserción se van con sus tablas.
DROP TABLE promocion_eventos;
DROP TABLE promocion_lotes;
DROP TABLE promocion_items;
DROP TABLE promociones;
DROP TABLE promocion_politicas;
DELETE FROM schema_migrations WHERE version = '0130_promociones_merma';
