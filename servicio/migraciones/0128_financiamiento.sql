-- RF-005 / SDD-18 (CA-18.01): financiamiento empresarial. Una necesidad de financiamiento por sociedad (empresa), con las ofertas
-- registradas a mano para compararlas y UNA decisión humana (aceptar una oferta o rechazar). Todo es simulación interna:
-- no se genera ninguna solicitud externa ni se contrata nada, y no hay tasas ni entidades reales.
-- `financiamientos` cambia de estado (abierta -> decidida); las ofertas y la decisión son de solo inserción (expediente protegido).
-- El acceso es por empresa: una sociedad ajena no ve el expediente (responde como si no existiera).

CREATE TABLE financiamientos (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    titulo TEXT NOT NULL CHECK (length(titulo) BETWEEN 1 AND 120),
    monto_necesario_clp BIGINT NOT NULL CHECK (monto_necesario_clp > 0),
    motivo TEXT NOT NULL CHECK (length(motivo) BETWEEN 1 AND 300),
    estado TEXT NOT NULL DEFAULT 'abierta' CHECK (estado IN ('abierta', 'decidida')),
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id)
);

CREATE TABLE financiamiento_ofertas (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    financiamiento_id TEXT NOT NULL,
    entidad TEXT NOT NULL CHECK (length(entidad) BETWEEN 1 AND 80),
    monto_clp BIGINT NOT NULL CHECK (monto_clp > 0),
    plazo_meses INTEGER NOT NULL CHECK (plazo_meses BETWEEN 1 AND 600),
    tasa_anual_bps INTEGER NOT NULL CHECK (tasa_anual_bps BETWEEN 0 AND 20000),
    vigente_hasta DATE NOT NULL,
    referencia TEXT CHECK (referencia IS NULL OR length(referencia) <= 80),
    registrada_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, financiamiento_id) REFERENCES financiamientos(empresa_id, id)
);
CREATE INDEX financiamiento_ofertas_por_fin ON financiamiento_ofertas (empresa_id, financiamiento_id, creado_en);

CREATE TABLE financiamiento_decisiones (
    empresa_id TEXT NOT NULL,
    financiamiento_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('aceptar', 'rechazar')),
    oferta_id TEXT,
    motivo TEXT NOT NULL CHECK (length(motivo) >= 10),
    referencia_contable TEXT CHECK (referencia_contable IS NULL OR length(referencia_contable) <= 80),
    decidida_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, financiamiento_id),
    FOREIGN KEY (empresa_id, financiamiento_id) REFERENCES financiamientos(empresa_id, id),
    FOREIGN KEY (empresa_id, oferta_id) REFERENCES financiamiento_ofertas(empresa_id, id),
    CHECK ((decision = 'aceptar') = (oferta_id IS NOT NULL))
);

CREATE TRIGGER financiamiento_ofertas_inmutables BEFORE UPDATE OR DELETE ON financiamiento_ofertas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER financiamiento_decisiones_inmutables BEFORE UPDATE OR DELETE ON financiamiento_decisiones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
