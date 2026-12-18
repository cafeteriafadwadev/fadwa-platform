-- Reversión de 0132_memoria_aprendizaje. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierde la memoria de experiencias, las versiones de modelo o regla, sus evaluaciones y las promociones
-- (lo que esté «en uso» deja de constar); el resto del sistema no cambia.
DROP TABLE promociones_modelo;
DROP TABLE evaluaciones_modelo;
DROP TABLE versiones_modelo;
DROP TABLE experiencias;
DELETE FROM schema_migrations WHERE version = '0132_memoria_aprendizaje';
