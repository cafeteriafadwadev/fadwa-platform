-- Reversión de 0115_cafeteria_pagos_proveedores. Se ejecuta a mano, en una transacción, solo con aprobación
-- y respaldo previo: borra los pagos registrados y los vencimientos. El runner no lee esta carpeta.
DROP TABLE IF EXISTS pagos_proveedor_anulaciones;
DROP TABLE IF EXISTS pagos_proveedor_aplicaciones;
DROP TABLE IF EXISTS pagos_proveedor;
ALTER TABLE facturas_compra DROP COLUMN IF EXISTS fecha_vencimiento;
DELETE FROM schema_migrations WHERE version = '0115_cafeteria_pagos_proveedores';
