-- Reversión de 0118_cafeteria_correcciones_supervisor. Se ejecuta a mano, en una transacción, solo con
-- aprobación y respaldo previo. El runner no lee esta carpeta. Los movimientos compensatorios quedan en el
-- kardex como ajustes (el saldo no cambia); se pierde el detalle de las correcciones y el rol supervisor.
ALTER TABLE movimientos_kardex DROP CONSTRAINT kardex_correccion_enlazada;
ALTER TABLE movimientos_kardex DROP CONSTRAINT kardex_correccion_fk;
ALTER TABLE movimientos_kardex DISABLE TRIGGER kardex_inmutable;
UPDATE movimientos_kardex SET causa = 'ajuste' WHERE causa = 'correccion';
ALTER TABLE movimientos_kardex ENABLE TRIGGER kardex_inmutable;
ALTER TABLE movimientos_kardex DROP COLUMN correccion_id;
ALTER TABLE movimientos_kardex DROP CONSTRAINT movimientos_kardex_causa_check;
ALTER TABLE movimientos_kardex
    ADD CONSTRAINT movimientos_kardex_causa_check CHECK (causa IN (
        'inventario_inicial', 'venta', 'entrega_virtual', 'guia_emitida', 'merma',
        'recepcion', 'liberacion_cuarentena', 'ajuste', 'reclamo', 'traslado', 'regularizacion'));
DROP TABLE correcciones_importe;
DROP TABLE correcciones_recepcion;
DELETE FROM membresias WHERE rol = 'supervisor';
ALTER TABLE membresias DROP CONSTRAINT membresias_rol_check;
ALTER TABLE membresias ADD CONSTRAINT membresias_rol_check
    CHECK (rol IN ('caja', 'produccion', 'bodega', 'administracion', 'finanzas', 'gerencia', 'auditoria', 'compras'));
DELETE FROM schema_migrations WHERE version = '0118_cafeteria_correcciones_supervisor';
