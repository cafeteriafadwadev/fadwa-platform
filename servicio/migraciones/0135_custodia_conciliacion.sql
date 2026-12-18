-- RF-074 / SDD-11 (CA-11.01): conciliación bancaria de depósitos de efectivo con segregación y excepciones.
-- Flujo completo: retiro -> custodia aceptada -> depósito registrado (parcial o agrupado) -> conciliado o excepción.
-- Tabla de solo inserción: una conciliación no se reescribe.

CREATE TABLE custodia_conciliaciones (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    deposito_id TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('conciliado', 'excepcion')),
    monto_deposito_clp INTEGER NOT NULL CHECK (monto_deposito_clp > 0),
    monto_banco_clp INTEGER NOT NULL CHECK (monto_banco_clp >= 0),
    diferencia_clp INTEGER NOT NULL,
    referencia_bancaria TEXT NOT NULL,
    nota TEXT,
    conciliado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, deposito_id),
    FOREIGN KEY (empresa_id, deposito_id) REFERENCES custodia_depositos(empresa_id, id)
);
CREATE TRIGGER custodia_conciliaciones_inmutables BEFORE UPDATE OR DELETE ON custodia_conciliaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
