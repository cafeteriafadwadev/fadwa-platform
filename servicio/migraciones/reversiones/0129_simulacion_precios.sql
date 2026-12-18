-- Reversión de 0129_simulacion_precios. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden las simulaciones de precio y sus decisiones (evidencia); carta, precios, recetas y ventas no
-- cambian porque las simulaciones nunca los modificaron.
DROP TABLE simulacion_precio_decisiones;
DROP TABLE simulaciones_precio;
DELETE FROM schema_migrations WHERE version = '0129_simulacion_precios';
