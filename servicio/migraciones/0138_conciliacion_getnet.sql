-- RF-041 / SDD-02 (CP-02.02, CP-02.03) y SDD-11: conciliación de liquidaciones Getnet. SIMULADA hasta VT-03 (sin muestras reales
-- de Getnet): el lote lo carga una persona (fixture sintético), no hay llamadas a Getnet ni credenciales. Cada lote se guarda con
-- su huella (el mismo contenido no se importa dos veces). La transacción Getnet es una por empresa, referencia y tipo: una
-- confirmación `incierta` queda pendiente y se completa con otra `aprobada` sin duplicar el efecto. Las diferencias (monto distinto,
-- liquidación sin pago, pago rechazado o reversa sin registrar) quedan visibles hasta una decisión humana, de solo inserción;
-- quien importó el lote no decide sus diferencias (segregación).

CREATE TABLE getnet_lotes (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    fecha_liquidacion DATE NOT NULL,
    origen TEXT NOT NULL CHECK (origen IN ('simulado', 'real')),
    hash_contenido TEXT NOT NULL,
    lineas INTEGER NOT NULL CHECK (lineas > 0),
    bruto_clp BIGINT NOT NULL,
    comision_clp BIGINT NOT NULL CHECK (comision_clp >= 0),
    neto_clp BIGINT NOT NULL,
    importado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, hash_contenido),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);

CREATE TABLE getnet_transacciones (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    referencia TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('venta', 'reversa')),
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    comision_clp INTEGER NOT NULL DEFAULT 0 CHECK (comision_clp >= 0),
    estado_getnet TEXT NOT NULL CHECK (estado_getnet IN ('aprobada', 'incierta')),
    resultado TEXT NOT NULL CHECK (resultado IN ('conciliada', 'monto_distinto', 'sin_pago', 'pago_pendiente', 'pago_rechazado',
                                                 'incierta', 'sin_reversa')),
    diferencia_clp INTEGER NOT NULL DEFAULT 0,
    pago_id TEXT,
    lote_id TEXT NOT NULL,
    decision TEXT CHECK (decision IN ('aceptar_diferencia', 'rechazar')),
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, referencia, tipo),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES getnet_lotes(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);
CREATE INDEX getnet_transacciones_ambito ON getnet_transacciones (empresa_id, sucursal_id, resultado, actualizado_en DESC);

CREATE TABLE getnet_decisiones (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    referencia TEXT NOT NULL,
    tipo TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('aceptar_diferencia', 'rechazar')),
    diferencia_clp INTEGER NOT NULL,
    motivo TEXT NOT NULL CHECK (length(trim(motivo)) >= 10),
    decidido_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (empresa_id, referencia, tipo),
    FOREIGN KEY (empresa_id, referencia, tipo) REFERENCES getnet_transacciones(empresa_id, referencia, tipo)
);
CREATE TRIGGER getnet_decisiones_inmutables BEFORE UPDATE OR DELETE ON getnet_decisiones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER getnet_lotes_inmutables BEFORE UPDATE OR DELETE ON getnet_lotes
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
