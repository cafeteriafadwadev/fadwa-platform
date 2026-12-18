-- RF-063 / SDD-19 (CA-19.08): operabilidad. Cuando un consumidor de la bandeja de salida falla, queda un registro por
-- evento y consumidor con el ámbito (empresa, sucursal), la operación (tipo y referencia del evento) y cuántos intentos van.
-- NUNCA se guarda el mensaje del error ni la carga del evento (pueden traer datos personales o secretos): solo la clase del error.
-- Al llegar al umbral el evento pasa a `en_revision`, sale un aviso dentro de la aplicación a administración y gerencia, y una
-- persona autorizada puede reintentar. Un reintento que funciona deja el registro `recuperado`.

CREATE TABLE fallos_integracion (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT,
    consumidor TEXT NOT NULL,
    evento_id BIGINT NOT NULL REFERENCES outbox_eventos(id),
    operacion TEXT NOT NULL,
    referencia TEXT NOT NULL,
    correlacion TEXT NOT NULL,
    intentos INTEGER NOT NULL DEFAULT 1 CHECK (intentos >= 0),
    error_clase TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'en_revision', 'recuperado')),
    primero_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    ultimo_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    recuperado_en TIMESTAMPTZ,
    UNIQUE (consumidor, evento_id)
);
CREATE INDEX fallos_integracion_ambito ON fallos_integracion (empresa_id, sucursal_id, estado, ultimo_en DESC);
