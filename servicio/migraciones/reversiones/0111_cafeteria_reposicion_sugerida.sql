-- Reversión de 0111_cafeteria_reposicion_sugerida (Incremento 2). Se ejecuta a mano, en una
-- transacción, solo con aprobación y respaldo previo. Falla a propósito si queda alguna membresía
-- con rol 'compras' o alguna solicitud 'autorizada': hay que resolverlas antes (decisión humana).
-- El runner (servicio/migracion.py) no lee esta carpeta: solo aplica servicio/migraciones/*.sql.
ALTER TABLE membresias DROP CONSTRAINT IF EXISTS membresias_rol_check;
ALTER TABLE membresias ADD CONSTRAINT membresias_rol_check
    CHECK (rol IN ('caja', 'produccion', 'bodega', 'administracion', 'finanzas', 'gerencia', 'auditoria'));
ALTER TABLE orden_lineas DROP COLUMN IF EXISTS cantidad_sugerida;
ALTER TABLE solicitud_lineas DROP COLUMN IF EXISTS cantidad_sugerida;
ALTER TABLE ordenes_compra DROP COLUMN IF EXISTS origen, DROP COLUMN IF EXISTS canal;
ALTER TABLE solicitudes_compra DROP CONSTRAINT IF EXISTS solicitudes_compra_estado_check;
ALTER TABLE solicitudes_compra ADD CONSTRAINT solicitudes_compra_estado_check
    CHECK (estado IN ('pendiente', 'convertida', 'rechazada'));
ALTER TABLE solicitudes_compra DROP COLUMN IF EXISTS origen;
DROP TABLE IF EXISTS cafeteria_reposicion;
DELETE FROM schema_migrations WHERE version = '0111_cafeteria_reposicion_sugerida';
