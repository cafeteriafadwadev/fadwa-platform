-- Ajustes de plataforma (clave/valor numérico). Solo lo que necesita servicio/iva.py:
-- tasa de IVA configurable, 19 % por defecto (Chile). Subconjunto de la migración de origen.
CREATE TABLE IF NOT EXISTS ajustes_plataforma (
    clave TEXT PRIMARY KEY,
    valor NUMERIC(8, 3) NOT NULL,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actualizado_por TEXT
);
INSERT INTO ajustes_plataforma (clave, valor, actualizado_por)
VALUES ('iva_porcentaje', 19, 'migracion_0022')
ON CONFLICT (clave) DO NOTHING;
