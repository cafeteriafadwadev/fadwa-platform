-- Reversión de 0128_financiamiento. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Se pierden las necesidades de financiamiento, sus ofertas y las decisiones registradas (el expediente):
-- exportar antes si hace falta conservarlos. No toca ninguna otra tabla.
DROP TABLE financiamiento_decisiones;
DROP TABLE financiamiento_ofertas;
DROP TABLE financiamientos;
DELETE FROM schema_migrations WHERE version = '0128_financiamiento';
