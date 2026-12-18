-- Reversión de 0125_cafeteria_proveedor_canal_pedido. Se ejecuta a mano, en una transacción, solo con aprobación y
-- respaldo previo. El runner no lee esta carpeta. Se pierde cómo se le pide a cada proveedor (página y WhatsApp).
ALTER TABLE proveedores DROP CONSTRAINT proveedores_canal_pedido_destino,
    DROP COLUMN whatsapp_pedido, DROP COLUMN sitio_pedido, DROP COLUMN canal_pedido;
DELETE FROM schema_migrations WHERE version = '0125_cafeteria_proveedor_canal_pedido';
