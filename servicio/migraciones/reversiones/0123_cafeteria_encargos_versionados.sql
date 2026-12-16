-- Reversión de 0123_cafeteria_encargos_versionados. Se ejecuta a mano, en una transacción, solo con aprobación y
-- respaldo previo. El runner no lee esta carpeta. Se pierde el historial de revisiones y el vínculo entre encargos de
-- una misma autorización; las órdenes y pedidos (todas sus versiones) siguen como documentos sueltos. Las versiones
-- reemplazadas de pedidos al encargado de compras volverían a verse como pendientes: revisarlas antes de revertir.
DROP TABLE encargo_revisiones;
ALTER TABLE solicitudes_compra DROP COLUMN version, DROP COLUMN autorizacion_id;
ALTER TABLE ordenes_compra DROP COLUMN version, DROP COLUMN autorizacion_id;
DELETE FROM schema_migrations WHERE version = '0123_cafeteria_encargos_versionados';
