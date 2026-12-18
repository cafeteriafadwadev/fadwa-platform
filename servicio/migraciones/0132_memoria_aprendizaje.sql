-- RF-084 / SDD-14 (CA-14.09): memoria y aprendizaje comercial.
-- Todo es de solo inserción: una lección se corrige con un registro nuevo enlazado (`corrige_id`), nunca editando. Una campaña
-- fallida conserva su evidencia y su resultado `fracaso`. Una versión de modelo o regla se evalúa OFFLINE contra una línea base y
-- solo una persona autorizada la promueve: nada se despliega solo. Un modelo o regla que usa datos externos exige la referencia
-- del permiso para usarlos (no se entrena sobre datos externos sin permiso).

CREATE TABLE experiencias (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT,
    tipo TEXT NOT NULL CHECK (tipo IN ('campana', 'experimento', 'regla', 'otro')),
    referencia TEXT NOT NULL,
    hipotesis TEXT NOT NULL,
    version_modelo TEXT,
    referencias JSONB NOT NULL DEFAULT '[]',
    decision_humana TEXT NOT NULL,
    resultado TEXT NOT NULL CHECK (resultado IN ('exito', 'fracaso', 'inconcluso')),
    leccion TEXT NOT NULL,
    evidencia TEXT NOT NULL,
    corrige_id TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, corrige_id) REFERENCES experiencias(empresa_id, id),
    CHECK (corrige_id IS NULL OR corrige_id <> id)
);
CREATE INDEX experiencias_ambito ON experiencias (empresa_id, sucursal_id, creado_en DESC);
CREATE UNIQUE INDEX experiencias_una_correccion ON experiencias (empresa_id, corrige_id) WHERE corrige_id IS NOT NULL;
CREATE TRIGGER experiencias_inmutables BEFORE UPDATE OR DELETE ON experiencias
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE versiones_modelo (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    version TEXT NOT NULL,
    descripcion TEXT NOT NULL,
    usa_datos_externos BOOLEAN NOT NULL DEFAULT false,
    permiso_datos_externos TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, nombre, version),
    CHECK (NOT usa_datos_externos OR length(btrim(COALESCE(permiso_datos_externos, ''))) > 0)
);
CREATE TRIGGER versiones_modelo_inmutables BEFORE UPDATE OR DELETE ON versiones_modelo
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE evaluaciones_modelo (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    linea_base_id TEXT,
    metrica TEXT NOT NULL,
    mayor_es_mejor BOOLEAN NOT NULL DEFAULT true,
    conjunto TEXT NOT NULL,
    valor_linea_base NUMERIC(24,6) NOT NULL,
    valor_version NUMERIC(24,6) NOT NULL,
    supera BOOLEAN NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, version_id) REFERENCES versiones_modelo(empresa_id, id),
    FOREIGN KEY (empresa_id, linea_base_id) REFERENCES versiones_modelo(empresa_id, id)
);
CREATE INDEX evaluaciones_modelo_version ON evaluaciones_modelo (empresa_id, version_id, creado_en DESC);
CREATE TRIGGER evaluaciones_modelo_inmutables BEFORE UPDATE OR DELETE ON evaluaciones_modelo
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE promociones_modelo (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    evaluacion_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('aprobada', 'rechazada')),
    motivo TEXT NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, version_id) REFERENCES versiones_modelo(empresa_id, id),
    FOREIGN KEY (empresa_id, evaluacion_id) REFERENCES evaluaciones_modelo(empresa_id, id)
);
CREATE INDEX promociones_modelo_version ON promociones_modelo (empresa_id, version_id, creado_en DESC);
CREATE TRIGGER promociones_modelo_inmutables BEFORE UPDATE OR DELETE ON promociones_modelo
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
