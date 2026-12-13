-- Reversión de 0119_cafeteria_precios_mercado. Se ejecuta a mano, en una transacción, solo con aprobación y
-- respaldo previo. El runner no lee esta carpeta. Se pierden las referencias de mercado y las cotizaciones;
-- costos, precios pagados e inventario no cambian.
DROP TABLE cotizaciones_proveedor;
DROP TABLE precios_mercado;
ALTER TABLE sucursales DROP COLUMN localidad;
DELETE FROM schema_migrations WHERE version = '0119_cafeteria_precios_mercado';
