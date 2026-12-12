-- Reversión de 0116_cafeteria_lista_semanal. Se ejecuta a mano, en una transacción, solo con aprobación y
-- respaldo previo: borra las listas guardadas. El runner no lee esta carpeta.
DROP TABLE IF EXISTS listas_compra_semanales;
DELETE FROM schema_migrations WHERE version = '0116_cafeteria_lista_semanal';
