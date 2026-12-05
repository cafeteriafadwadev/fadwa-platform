-- Perímetro empresarial (RF-001, SDD-19 CA-19.01): sociedades del grupo y sus unidades.
-- Fadwa no es el maestro de sociedades: esto es la proyección del CORE. Mientras el contrato del
-- CORE no exista (ADR-002, DA-03) las filas nacen de un simulador de datos sintéticos (origen = 'simulador').
-- Reversión: DROP TABLE unidades; DROP TABLE sociedades;
CREATE TABLE sociedades (
    id TEXT PRIMARY KEY CHECK (id ~ '^[A-Z][A-Z0-9-]{2,39}$'),
    rut TEXT NOT NULL UNIQUE,
    razon_social TEXT NOT NULL CHECK (length(razon_social) BETWEEN 2 AND 120),
    activa BOOLEAN NOT NULL DEFAULT true,
    origen TEXT NOT NULL CHECK (origen IN ('simulador', 'core')),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE unidades (
    id TEXT PRIMARY KEY,
    sociedad_id TEXT NOT NULL REFERENCES sociedades(id),
    nombre TEXT NOT NULL CHECK (length(nombre) BETWEEN 2 AND 80),
    tiene_pos BOOLEAN NOT NULL DEFAULT false,
    activa BOOLEAN NOT NULL DEFAULT true,
    origen TEXT NOT NULL CHECK (origen IN ('simulador', 'core')),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (sociedad_id, nombre)
);
CREATE INDEX unidades_por_sociedad ON unidades (sociedad_id);
