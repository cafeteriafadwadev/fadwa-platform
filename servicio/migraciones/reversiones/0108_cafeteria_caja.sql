-- Antes: revertir 0113_cafeteria_custodia_depositos (depende de caja_movimientos).
-- Reversión de 0108_cafeteria_caja (Incremento 3). Se ejecuta a mano, en una transacción, solo con
-- aprobación y respaldo previo: borra los turnos y movimientos de caja registrados.
-- El runner (servicio/migracion.py) no lee esta carpeta: solo aplica servicio/migraciones/*.sql.
DROP TRIGGER IF EXISTS caja_movimientos_turno_abierto ON caja_movimientos;
DROP FUNCTION IF EXISTS caja_movimiento_turno_abierto();
DROP TABLE IF EXISTS caja_movimientos;
DROP TRIGGER IF EXISTS caja_turnos_inmutable ON caja_turnos;
DROP TABLE IF EXISTS caja_turnos;
DROP FUNCTION IF EXISTS caja_turno_cerrado_inmutable();
DELETE FROM ajustes_plataforma WHERE clave = 'caja_tolerancia_revision_clp';
DELETE FROM schema_migrations WHERE version = '0108_cafeteria_caja';
