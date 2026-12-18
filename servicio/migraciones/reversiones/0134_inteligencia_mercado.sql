-- Reversión de 0134_inteligencia_mercado. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden competidores, fuentes, recolecciones, observaciones, señales y eventos locales
-- de inteligencia de mercado; el POS, la carta, el inventario y la contabilidad no cambian.
DROP TABLE mi_evento_propuestas;
DROP TABLE mi_eventos_locales;
DROP TABLE mi_senales;
DROP TABLE mi_observaciones;
DROP TABLE mi_recolecciones;
DROP TABLE mi_fuente_eventos;
DROP TABLE mi_fuentes;
DROP TABLE mi_competidores;
DELETE FROM schema_migrations WHERE version = '0134_inteligencia_mercado';
