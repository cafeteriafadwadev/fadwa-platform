-- RF-083 / SDD-14 (CA-14.08): experimentación comercial.
-- Un experimento tiene un plan VERSIONADO (solo inserción) que fija, antes de ejecutar: hipótesis, KPI primario, período, base
-- comparable, reglas de exclusión, mínimo de evidencia y presupuesto. Registra decisión, exposición y resultado en una bitácora de
-- solo inserción. El resultado se calcula con las ventas liquidadas del POS (sin escribir en él) y queda `inconcluso` si la base es
-- incompleta. Cancelar conserva toda la historia. Una comparación simple nunca se presenta como causalidad.

CREATE TABLE experimentos (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'plan' CHECK (estado IN ('plan', 'en_ejecucion', 'concluido', 'inconcluso', 'cancelado')),
    version_vigente INTEGER NOT NULL DEFAULT 1 CHECK (version_vigente > 0),
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);

CREATE TABLE experimento_planes (
    empresa_id TEXT NOT NULL,
    experimento_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    hipotesis TEXT NOT NULL CHECK (length(btrim(hipotesis)) >= 10),
    kpi_primario TEXT NOT NULL CHECK (kpi_primario IN ('ventas_netas_clp', 'unidades', 'cuentas', 'margen_clp')),
    periodo_desde DATE NOT NULL,
    periodo_hasta DATE NOT NULL,
    base_desde DATE NOT NULL,
    base_hasta DATE NOT NULL,
    grupo_comparable TEXT NOT NULL CHECK (length(btrim(grupo_comparable)) >= 5),
    exclusiones JSONB NOT NULL CHECK (jsonb_typeof(exclusiones) = 'array' AND jsonb_array_length(exclusiones) >= 1),
    minimo_dias_evidencia INTEGER NOT NULL CHECK (minimo_dias_evidencia >= 1),
    presupuesto_clp INTEGER NOT NULL CHECK (presupuesto_clp >= 0),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, experimento_id, version),
    FOREIGN KEY (empresa_id, experimento_id) REFERENCES experimentos(empresa_id, id),
    CHECK (periodo_desde <= periodo_hasta AND base_desde <= base_hasta AND base_hasta < periodo_desde)
);

CREATE TABLE experimento_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    experimento_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('plan', 'inicio', 'exposicion', 'decision', 'cancelacion')),
    datos JSONB NOT NULL DEFAULT '{}'::jsonb,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, experimento_id) REFERENCES experimentos(empresa_id, id)
);
CREATE INDEX experimento_eventos_por_experimento ON experimento_eventos (empresa_id, experimento_id, id);

CREATE TABLE experimento_resultados (
    empresa_id TEXT NOT NULL,
    experimento_id TEXT NOT NULL,
    plan_version INTEGER NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('concluido', 'inconcluso')),
    metricas JSONB NOT NULL,
    limitaciones JSONB NOT NULL,
    reconciliacion JSONB NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, experimento_id),
    FOREIGN KEY (empresa_id, experimento_id) REFERENCES experimentos(empresa_id, id)
);

-- Historia que no se edita ni se borra.
CREATE TRIGGER experimento_planes_inmutables BEFORE UPDATE OR DELETE ON experimento_planes
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER experimento_eventos_inmutables BEFORE UPDATE OR DELETE ON experimento_eventos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER experimento_resultados_inmutables BEFORE UPDATE OR DELETE ON experimento_resultados
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
