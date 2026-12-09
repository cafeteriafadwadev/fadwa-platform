-- Reversión de 0112_cafeteria_cierre_diario (Incremento 3). Se ejecuta a mano, en una transacción,
-- solo con aprobación y respaldo previo: borra el historial de cierres diarios.
-- El runner (servicio/migracion.py) no lee esta carpeta: solo aplica servicio/migraciones/*.sql.
DROP TRIGGER IF EXISTS caja_turnos_dia_abierto ON caja_turnos;
DROP FUNCTION IF EXISTS caja_turno_dia_abierto();
DROP TABLE IF EXISTS caja_dias;
DELETE FROM schema_migrations WHERE version = '0112_cafeteria_cierre_diario';
