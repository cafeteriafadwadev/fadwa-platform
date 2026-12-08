-- Reversión de 0109_cafeteria_reclamos_notas_credito (Incremento 2). Se ejecuta a mano, en una
-- transacción, solo con aprobación y respaldo previo: borra reclamos y notas de crédito registrados.
-- El runner (servicio/migracion.py) no lee esta carpeta: solo aplica servicio/migraciones/*.sql.
DROP TABLE IF EXISTS notas_credito_compra;
DROP TABLE IF EXISTS reclamos_compra;
DROP FUNCTION IF EXISTS reclamo_compra_cierre_unico();
DELETE FROM schema_migrations WHERE version = '0109_cafeteria_reclamos_notas_credito';
