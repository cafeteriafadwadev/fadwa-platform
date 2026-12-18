-- RF-044 / RF-045 · SDD-16 (CA-16.01, CA-16.02), SOLO SIMULACIÓN: VT-04 (Nubox y Previred sin definir) impide integrar.
-- Contabilidad: lotes de exportación por sociedad y período con control por movimiento (un movimiento de origen no entra en dos
-- lotes activos), conciliación de aceptados y rechazados, y reverso por contra-asiento. Personal: turnos efectivos con historia,
-- remuneraciones ESTIMADAS (sin valor legal) y planilla simulada. Todo queda marcado `simulado`; no hay red ni credenciales.
-- Personal se identifica con una referencia sintética (nunca RUT ni nombre) y solo lo ve gerencia.

CREATE TABLE exportaciones_contables (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    periodo TEXT NOT NULL CHECK (periodo ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    contrato_version INTEGER NOT NULL DEFAULT 1 CHECK (contrato_version > 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('original', 'reverso')),
    reversa_de TEXT,
    estado TEXT NOT NULL DEFAULT 'generado'
        CHECK (estado IN ('generado', 'conciliado', 'conciliado_con_rechazos', 'revertido')),
    simulado BOOLEAN NOT NULL DEFAULT true CHECK (simulado),
    lineas INTEGER NOT NULL CHECK (lineas > 0),
    total_clp BIGINT NOT NULL CHECK (total_clp > 0),
    aceptado_clp BIGINT NOT NULL DEFAULT 0 CHECK (aceptado_clp >= 0),
    rechazado_clp BIGINT NOT NULL DEFAULT 0 CHECK (rechazado_clp >= 0),
    huella TEXT NOT NULL,
    clave TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    enviado_en TIMESTAMPTZ,
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id) REFERENCES empresas(id),
    CHECK (aceptado_clp + rechazado_clp <= total_clp),
    CHECK ((tipo = 'reverso') = (reversa_de IS NOT NULL))
);
CREATE UNIQUE INDEX exportaciones_contables_clave_uq ON exportaciones_contables (empresa_id, clave) WHERE clave IS NOT NULL;
CREATE INDEX exportaciones_contables_periodo ON exportaciones_contables (empresa_id, periodo, creado_en DESC);

CREATE TABLE exportacion_items (
    empresa_id TEXT NOT NULL,
    lote_id TEXT NOT NULL,
    linea INTEGER NOT NULL CHECK (linea > 0),
    origen TEXT NOT NULL CHECK (origen IN ('venta', 'pago_proveedor', 'factura_compra')),
    origen_id TEXT NOT NULL,
    fecha DATE NOT NULL,
    cuenta_debe TEXT NOT NULL,
    cuenta_haber TEXT NOT NULL,
    monto_clp BIGINT NOT NULL CHECK (monto_clp > 0),
    glosa TEXT NOT NULL,
    sentido TEXT NOT NULL CHECK (sentido IN ('original', 'reverso')),
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'aceptado', 'rechazado')),
    motivo TEXT,
    activo BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (empresa_id, lote_id, linea),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES exportaciones_contables(empresa_id, id)
);
-- Un movimiento de origen no puede estar en dos lotes originales activos: exportar dos veces no duplica.
CREATE UNIQUE INDEX exportacion_items_unico ON exportacion_items (empresa_id, origen, origen_id)
    WHERE sentido = 'original' AND activo;

CREATE TABLE personal_turnos (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    persona_ref TEXT NOT NULL CHECK (persona_ref ~ '^[A-Z]{1,3}-[0-9]{3,6}$'),
    turno TEXT NOT NULL CHECK (turno IN ('manana', 'tarde', 'noche', 'partido')),
    inicio TIMESTAMPTZ NOT NULL,
    fin TIMESTAMPTZ,
    registrado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    CHECK (fin IS NULL OR fin >= inicio)
);
-- Un solo turno abierto por persona; los cambios de turno cierran el anterior y nunca lo borran (la historia se conserva).
CREATE UNIQUE INDEX personal_turnos_abierto_uq ON personal_turnos (empresa_id, persona_ref) WHERE fin IS NULL;
CREATE INDEX personal_turnos_por_sucursal ON personal_turnos (empresa_id, sucursal_id, inicio DESC);

CREATE FUNCTION personal_no_borrar() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'la tabla % no admite borrados', TG_TABLE_NAME USING ERRCODE = '42501';
END;
$$;
CREATE TRIGGER personal_turnos_sin_borrado BEFORE DELETE ON personal_turnos
    FOR EACH ROW EXECUTE FUNCTION personal_no_borrar();

CREATE TABLE remuneraciones_simuladas (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    periodo TEXT NOT NULL CHECK (periodo ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    persona_ref TEXT NOT NULL CHECK (persona_ref ~ '^[A-Z]{1,3}-[0-9]{3,6}$'),
    bruto_clp BIGINT NOT NULL CHECK (bruto_clp > 0),
    pension_est_clp BIGINT NOT NULL CHECK (pension_est_clp >= 0),
    salud_est_clp BIGINT NOT NULL CHECK (salud_est_clp >= 0),
    liquido_est_clp BIGINT NOT NULL CHECK (liquido_est_clp >= 0),
    estimado BOOLEAN NOT NULL DEFAULT true CHECK (estimado),
    simulado BOOLEAN NOT NULL DEFAULT true CHECK (simulado),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, periodo, persona_ref),
    FOREIGN KEY (empresa_id) REFERENCES empresas(id)
);
CREATE TRIGGER remuneraciones_simuladas_sin_borrado BEFORE DELETE ON remuneraciones_simuladas
    FOR EACH ROW EXECUTE FUNCTION personal_no_borrar();

CREATE TABLE planillas_previred_simuladas (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    periodo TEXT NOT NULL CHECK (periodo ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    personas INTEGER NOT NULL CHECK (personas > 0),
    huella TEXT NOT NULL,
    simulado BOOLEAN NOT NULL DEFAULT true CHECK (simulado),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id) REFERENCES empresas(id)
);
CREATE INDEX planillas_previred_periodo ON planillas_previred_simuladas (empresa_id, periodo, creado_en DESC);
