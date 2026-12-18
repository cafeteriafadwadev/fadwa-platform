-- Reversión de 0140_credito_facturacion_mensual. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden las facturas mensuales SIMULADAS, sus vínculos con guías y los abonos registrados.
-- Las guías, las salidas y el kardex no cambian.
DROP TABLE abonos_credito;
DROP TABLE factura_mensual_guias;
DROP TABLE facturas_mensuales;
DELETE FROM schema_migrations WHERE version = '0140_credito_facturacion_mensual';
