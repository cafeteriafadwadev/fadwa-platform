-- Reversión de 0113_cafeteria_custodia_depositos (Incremento 3). Se ejecuta a mano, en una
-- transacción, solo con aprobación y respaldo previo: borra recepciones, depósitos y avisos.
-- El runner (servicio/migracion.py) no lee esta carpeta: solo aplica servicio/migraciones/*.sql.
DROP TABLE IF EXISTS custodia_aplicaciones;
DROP TABLE IF EXISTS custodia_depositos;
DROP TABLE IF EXISTS custodia_recepciones;
DROP TABLE IF EXISTS notificacion_push;
DROP TABLE IF EXISTS push_suscripciones;
DROP TABLE IF EXISTS notificacion_lecturas;
DROP TABLE IF EXISTS notificaciones;
DELETE FROM schema_migrations WHERE version = '0113_cafeteria_custodia_depositos';
