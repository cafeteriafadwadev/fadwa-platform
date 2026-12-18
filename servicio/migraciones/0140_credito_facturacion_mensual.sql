-- RF-014 / RF-043 (SDD-04, CP-04.02 a CP-04.04): facturación mensual y cobranza del crédito empresarial, SIMULADAS.
-- VT-02 (circuito de guía y factura mensual con Contabilidad) sigue abierta: las facturas llevan `simulada = true` y un CHECK
-- impide guardar una que no lo sea. Facturar y cobrar NUNCA tocan las guías, las salidas ni el kardex: solo agregan registros.
-- Una guía tiene como máximo una factura activa (índice único parcial): la doble facturación se rechaza (CP-04.04).

CREATE TABLE facturas_mensuales (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cliente_id TEXT NOT NULL,
    periodo TEXT NOT NULL CHECK (periodo ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    folio TEXT NOT NULL,
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    simulada BOOLEAN NOT NULL DEFAULT true CHECK (simulada),
    plazo_dias INTEGER NOT NULL CHECK (plazo_dias BETWEEN 0 AND 120),
    vence_en DATE NOT NULL,
    estado TEXT NOT NULL DEFAULT 'emitida' CHECK (estado IN ('emitida', 'anulada')),
    motivo_anulacion TEXT,
    anulada_por TEXT,
    anulada_en TIMESTAMPTZ,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, folio),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, cliente_id) REFERENCES clientes_credito(empresa_id, id),
    CHECK ((estado = 'anulada') = (anulada_en IS NOT NULL))
);
CREATE UNIQUE INDEX facturas_mensuales_periodo_uq ON facturas_mensuales (empresa_id, sucursal_id, cliente_id, periodo)
    WHERE estado = 'emitida';
CREATE TRIGGER facturas_mensuales_sin_borrado BEFORE DELETE ON facturas_mensuales
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE factura_mensual_guias (
    empresa_id TEXT NOT NULL,
    factura_id TEXT NOT NULL,
    guia_id TEXT NOT NULL,
    activa BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (empresa_id, factura_id, guia_id),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_mensuales(empresa_id, id),
    FOREIGN KEY (empresa_id, guia_id) REFERENCES guias(empresa_id, id)
);
CREATE UNIQUE INDEX factura_mensual_guias_activa_uq ON factura_mensual_guias (empresa_id, guia_id) WHERE activa;
CREATE TRIGGER factura_mensual_guias_sin_borrado BEFORE DELETE ON factura_mensual_guias
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Abonos de cobranza: solo inserción. La referencia externa es única por empresa (repetir un abono no lo duplica).
CREATE TABLE abonos_credito (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    factura_id TEXT NOT NULL,
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    medio TEXT NOT NULL CHECK (medio IN ('transferencia', 'cheque', 'efectivo', 'otro')),
    referencia TEXT NOT NULL,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, referencia),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_mensuales(empresa_id, id)
);
CREATE INDEX abonos_credito_factura ON abonos_credito (empresa_id, factura_id);
CREATE TRIGGER abonos_credito_inmutables BEFORE UPDATE OR DELETE ON abonos_credito
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
