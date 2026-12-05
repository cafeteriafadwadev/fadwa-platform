-- Claves de idempotencia por empresa. Subconjunto de la migración de origen
-- (las tablas de habitaciones, tarifas y reservas del hotel no se incluyen).
CREATE TABLE claves_idempotencia (
    empresa_id TEXT NOT NULL,
    clave TEXT NOT NULL,
    hash_cuerpo TEXT NOT NULL,
    codigo_respuesta INTEGER NOT NULL,
    cuerpo_respuesta JSONB NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, clave)
);
