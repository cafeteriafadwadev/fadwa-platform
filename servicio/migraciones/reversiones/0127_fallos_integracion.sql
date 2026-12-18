-- Reversión de 0127_fallos_integracion. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierde el historial de fallos de integración; los eventos de la bandeja de salida no cambian (los que
-- estén `en_revision` hay que devolverlos a `pendiente` a mano) y los avisos ya emitidos quedan (son de solo inserción).
DROP TABLE fallos_integracion;
DELETE FROM schema_migrations WHERE version = '0127_fallos_integracion';
