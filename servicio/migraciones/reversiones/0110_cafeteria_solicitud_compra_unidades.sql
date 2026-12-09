-- Reversión de 0110_cafeteria_solicitud_compra_unidades (Incremento 2). Se ejecuta a mano, en una
-- transacción, solo con aprobación y respaldo previo: borra solicitudes de compra y los datos de
-- conversión de unidades (las cantidades ya convertidas de las facturas quedan como están).
-- El runner (servicio/migracion.py) no lee esta carpeta: solo aplica servicio/migraciones/*.sql.
ALTER TABLE diferencias_abastecimiento DROP COLUMN IF EXISTS factor;
ALTER TABLE factura_lineas DROP COLUMN IF EXISTS factor, DROP COLUMN IF EXISTS precio_documento_clp,
    DROP COLUMN IF EXISTS unidad_documento, DROP COLUMN IF EXISTS cantidad_documento;
ALTER TABLE cafeteria_equivalencias_proveedor DROP COLUMN IF EXISTS factor;
ALTER TABLE ordenes_compra DROP CONSTRAINT IF EXISTS orden_desde_solicitud, DROP COLUMN IF EXISTS solicitud_id;
DROP TABLE IF EXISTS solicitud_lineas;
DROP TABLE IF EXISTS solicitudes_compra;
DROP FUNCTION IF EXISTS solicitud_compra_resolucion_unica();
DELETE FROM schema_migrations WHERE version = '0110_cafeteria_solicitud_compra_unidades';
