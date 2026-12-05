-- Cafetería · reversa de pago (RF-012, SDD-02: "una reversa conserva el pago original").
-- El pago confirmado no se modifica; la reversa es un registro vinculado, uno por pago.
CREATE TABLE reversas_pago (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    pago_id TEXT NOT NULL,
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    motivo TEXT NOT NULL CHECK (length(trim(motivo)) > 0),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    CONSTRAINT una_reversa_por_pago UNIQUE (empresa_id, pago_id),
    FOREIGN KEY (empresa_id, pago_id) REFERENCES pagos(empresa_id, id)
);

CREATE TRIGGER reversas_inmutables BEFORE UPDATE OR DELETE ON reversas_pago
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
