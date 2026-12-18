-- RF-081 / SDD-14 (CA-14.06): simulación de precios. Una simulación estima la contribución (precio neto - costo variable neto) x
-- unidades de un producto en un local para uno o más escenarios, con sus supuestos (costo y su origen, elasticidad explícita o
-- desconocida, benchmark solo como contexto), una recomendación de rango con vigencia y alertas.
-- Es evidencia versionada: de solo inserción (cada simulación nueva del mismo producto y local sube la versión) y la decisión
-- humana (aprobada o rechazada) es una fila aparte. NINGUNA de las dos cambia carta, precios ni recetas: un cambio de precio sigue
-- siendo el flujo de RF-010. No existe columna ni función para igualar el precio de un competidor.

CREATE TABLE simulaciones_precio (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    producto_version INTEGER NOT NULL,
    precio_actual_clp INTEGER NOT NULL CHECK (precio_actual_clp > 0),
    costo_variable_neto_clp INTEGER NOT NULL CHECK (costo_variable_neto_clp >= 0),
    costo_origen TEXT NOT NULL CHECK (costo_origen IN ('manual', 'historico')),
    costo_historico_clp INTEGER CHECK (costo_historico_clp IS NULL OR costo_historico_clp >= 0),
    elasticidad NUMERIC(8, 3) CHECK (elasticidad IS NULL OR elasticidad <= 0),
    benchmark_neto_clp INTEGER CHECK (benchmark_neto_clp IS NULL OR benchmark_neto_clp > 0),
    vigencia_dias INTEGER NOT NULL CHECK (vigencia_dias BETWEEN 1 AND 90),
    supuestos JSONB NOT NULL,
    escenarios JSONB NOT NULL,
    sensibilidad JSONB NOT NULL,
    recomendacion JSONB NOT NULL,
    alertas JSONB NOT NULL,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, producto_id, version),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, producto_id) REFERENCES productos_venta(empresa_id, id)
);
CREATE INDEX simulaciones_precio_producto ON simulaciones_precio (empresa_id, sucursal_id, producto_id, version DESC);

CREATE TABLE simulacion_precio_decisiones (
    empresa_id TEXT NOT NULL,
    simulacion_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('aprobada', 'rechazada')),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) >= 10),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, simulacion_id),
    FOREIGN KEY (empresa_id, simulacion_id) REFERENCES simulaciones_precio(empresa_id, id)
);

CREATE TRIGGER simulaciones_precio_inmutables BEFORE UPDATE OR DELETE ON simulaciones_precio
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER simulacion_precio_decisiones_inmutables BEFORE UPDATE OR DELETE ON simulacion_precio_decisiones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
