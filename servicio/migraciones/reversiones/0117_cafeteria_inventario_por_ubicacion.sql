-- Reversión de 0117_cafeteria_inventario_por_ubicacion. Se ejecuta a mano, en una transacción, solo con
-- aprobación y respaldo previo. El runner no lee esta carpeta. El saldo total de cada insumo no cambia: los
-- movimientos de traslado y regularización suman cero y se retiran junto con sus tablas; las bajas quedan
-- como merma, sin su detalle. Las ubicaciones se pierden (todo vuelve a un solo saldo por local).
ALTER TABLE movimientos_kardex DISABLE TRIGGER kardex_inmutable;
DELETE FROM movimientos_kardex WHERE causa IN ('traslado', 'regularizacion');
ALTER TABLE movimientos_kardex ENABLE TRIGGER kardex_inmutable;
ALTER TABLE movimientos_kardex DROP CONSTRAINT movimientos_kardex_causa_check;
ALTER TABLE movimientos_kardex DROP COLUMN ubicacion_id, DROP COLUMN traslado_id, DROP COLUMN baja_id,
    ADD CONSTRAINT movimientos_kardex_causa_check CHECK (causa IN (
        'inventario_inicial', 'venta', 'entrega_virtual', 'guia_emitida', 'merma',
        'recepcion', 'liberacion_cuarentena', 'ajuste', 'reclamo'));
ALTER TABLE conteos_inventario DROP COLUMN ubicacion_id;
ALTER TABLE recepcion_lineas DROP COLUMN ubicacion_id;
ALTER TABLE cafeteria_reposicion DROP COLUMN minimo_operativa;
DROP TABLE bajas_inventario;
DROP TABLE traslados_inventario;
DROP TRIGGER sucursales_ubicaciones ON sucursales;
DROP FUNCTION sucursal_crea_ubicaciones();
DROP TABLE ubicaciones;
DELETE FROM schema_migrations WHERE version = '0117_cafeteria_inventario_por_ubicacion';
