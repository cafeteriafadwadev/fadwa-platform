-- Reversión de 0131_experimentacion. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden los planes, la bitácora y los resultados de los experimentos (la historia de decisiones
-- comerciales): conviene exportarlos antes. Las ventas, cuentas y el kardex no cambian.
DROP TABLE experimento_resultados;
DROP TABLE experimento_eventos;
DROP TABLE experimento_planes;
DROP TABLE experimentos;
DELETE FROM schema_migrations WHERE version = '0131_experimentacion';
