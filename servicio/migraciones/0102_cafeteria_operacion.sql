-- Vertical Cafetería Fadwa (RF-010 a RF-015, RF-020, RF-021, RF-025): carta versionada, mesas, cuentas,
-- unidades de consumo, comandas, pagos, guías, salidas e inventario (kardex). Independiente del hotel.
-- Depende de 0101_core_estructura. Cantidades NUMERIC(18,6); importes en CLP enteros. Costo desconocido = NULL, nunca 0.

CREATE TABLE insumos (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    unidad TEXT NOT NULL CHECK (unidad IN ('g', 'ml', 'u', 'porcion')),
    costo_referencia_clp NUMERIC(18,6) CHECK (costo_referencia_clp IS NULL OR costo_referencia_clp >= 0),
    PRIMARY KEY (empresa_id, id)
);

CREATE TABLE productos_venta (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    PRIMARY KEY (empresa_id, id)
);

-- Versión inmutable de precio, estación y receta (RF-010): la venta conserva la versión aplicada.
CREATE TABLE producto_versiones (
    empresa_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    precio_clp INTEGER NOT NULL CHECK (precio_clp > 0),
    estacion TEXT NOT NULL CHECK (estacion IN ('barra', 'cocina', 'vitrina')),
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, producto_id, version),
    FOREIGN KEY (empresa_id, producto_id) REFERENCES productos_venta(empresa_id, id)
);

CREATE TABLE receta_lineas (
    empresa_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    insumo_id TEXT NOT NULL,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad > 0),
    PRIMARY KEY (empresa_id, producto_id, version, insumo_id),
    FOREIGN KEY (empresa_id, producto_id, version) REFERENCES producto_versiones(empresa_id, producto_id, version),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);

-- Carta por sucursal: qué versión está vigente y si está disponible.
CREATE TABLE carta_sucursal (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    disponible BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (empresa_id, sucursal_id, producto_id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, producto_id, version) REFERENCES producto_versiones(empresa_id, producto_id, version)
);

CREATE TABLE mesas (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    PRIMARY KEY (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);

-- Clientes con crédito empresarial (RF-014): solo empresas autorizadas, identificadas por RUT.
CREATE TABLE clientes_credito (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    rut TEXT NOT NULL,
    razon_social TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('empresa', 'persona_natural')),
    credito_autorizado BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, rut)
);

CREATE TABLE cuentas (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    id TEXT NOT NULL,
    modalidad TEXT NOT NULL CHECK (modalidad IN ('ordinaria', 'virtual', 'credito')),
    mesa_id TEXT,
    responsable TEXT,
    cliente_id TEXT,
    estado TEXT NOT NULL DEFAULT 'abierta' CHECK (estado IN ('abierta', 'liquidada', 'anulada')),
    total_clp INTEGER NOT NULL DEFAULT 0 CHECK (total_clp >= 0),
    pagado_clp INTEGER NOT NULL DEFAULT 0 CHECK (pagado_clp >= 0),
    version INTEGER NOT NULL DEFAULT 0,
    abierta_por TEXT NOT NULL,
    abierta_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    liquidada_en TIMESTAMPTZ,
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, mesa_id) REFERENCES mesas(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, cliente_id) REFERENCES clientes_credito(empresa_id, id),
    CHECK (modalidad <> 'virtual' OR responsable IS NOT NULL),
    CHECK (modalidad <> 'credito' OR cliente_id IS NOT NULL),
    CHECK (pagado_clp <= total_clp OR estado = 'liquidada')
);

CREATE TABLE lineas_cuenta (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    producto_version INTEGER NOT NULL,
    precio_unitario_clp INTEGER NOT NULL CHECK (precio_unitario_clp > 0),
    cantidad INTEGER NOT NULL CHECK (cantidad > 0),
    observacion TEXT NOT NULL DEFAULT '',
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, cuenta_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id) REFERENCES cuentas(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, producto_id, producto_version) REFERENCES producto_versiones(empresa_id, producto_id, version)
);

-- Unidad de consumo: identidad estable por unidad vendida (RF-021).
CREATE TABLE unidades_consumo (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    linea_id TEXT NOT NULL,
    estacion TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'registrada'
        CHECK (estado IN ('registrada', 'enviada', 'preparada', 'entregada', 'cancelada', 'baja')),
    reemplaza_a TEXT,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id, linea_id) REFERENCES lineas_cuenta(empresa_id, sucursal_id, cuenta_id, id)
);
CREATE INDEX unidades_por_cuenta ON unidades_consumo (empresa_id, cuenta_id);

-- Comanda por estación con número de revisión (RF-011).
CREATE TABLE comandas (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    estacion TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id) REFERENCES cuentas(empresa_id, sucursal_id, id)
);

CREATE TABLE comanda_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    comanda_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    unidad_id TEXT NOT NULL,
    evento TEXT NOT NULL CHECK (evento IN ('enviada', 'cancelada', 'preparada', 'entregada', 'baja')),
    actor TEXT NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, comanda_id) REFERENCES comandas(empresa_id, id),
    FOREIGN KEY (empresa_id, unidad_id) REFERENCES unidades_consumo(empresa_id, id)
);

-- Pagos (RF-012): una referencia externa se aplica una sola vez por medio y empresa.
CREATE TABLE pagos (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    medio TEXT NOT NULL CHECK (medio IN ('efectivo', 'tarjeta', 'transferencia')),
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    aplicado_clp INTEGER NOT NULL DEFAULT 0 CHECK (aplicado_clp >= 0),
    cambio_clp INTEGER NOT NULL DEFAULT 0 CHECK (cambio_clp >= 0),
    estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'confirmado', 'rechazado')),
    referencia_externa TEXT NOT NULL,
    registrado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    confirmado_en TIMESTAMPTZ,
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, medio, referencia_externa),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id) REFERENCES cuentas(empresa_id, sucursal_id, id)
);

-- Guías de despacho (RF-014, RF-043). SIMULADAS hasta VT-02: no hay emisión real.
CREATE TABLE guias (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    cliente_id TEXT NOT NULL,
    folio TEXT NOT NULL,
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    simulada BOOLEAN NOT NULL DEFAULT true,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, folio),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id) REFERENCES cuentas(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, cliente_id) REFERENCES clientes_credito(empresa_id, id)
);

CREATE TABLE guia_unidades (
    empresa_id TEXT NOT NULL,
    guia_id TEXT NOT NULL,
    unidad_id TEXT NOT NULL,
    PRIMARY KEY (empresa_id, unidad_id),
    FOREIGN KEY (empresa_id, guia_id) REFERENCES guias(empresa_id, id),
    FOREIGN KEY (empresa_id, unidad_id) REFERENCES unidades_consumo(empresa_id, id)
);

-- Salida definitiva (RF-020, RF-021): una sola por empresa, sucursal y unidad de consumo.
CREATE TABLE salidas_inventario (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    id TEXT NOT NULL,
    unidad_id TEXT NOT NULL,
    causa TEXT NOT NULL CHECK (causa IN ('venta', 'entrega_virtual', 'guia_emitida', 'merma')),
    referencia TEXT NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    CONSTRAINT salida_unica_por_unidad UNIQUE (empresa_id, sucursal_id, unidad_id),
    FOREIGN KEY (empresa_id, sucursal_id, unidad_id) REFERENCES unidades_consumo(empresa_id, sucursal_id, id)
);

-- Kardex: origen auditable del saldo. Entradas positivas, salidas negativas.
CREATE TABLE movimientos_kardex (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad <> 0),
    causa TEXT NOT NULL CHECK (causa IN ('inventario_inicial', 'venta', 'entrega_virtual', 'guia_emitida', 'merma')),
    salida_id TEXT,
    costo_unitario_clp NUMERIC(18,6),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, salida_id) REFERENCES salidas_inventario(empresa_id, id)
);
CREATE INDEX kardex_por_insumo ON movimientos_kardex (empresa_id, sucursal_id, insumo_id);

CREATE TRIGGER kardex_inmutable BEFORE UPDATE OR DELETE ON movimientos_kardex
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER salidas_inmutables BEFORE UPDATE OR DELETE ON salidas_inventario
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER versiones_inmutables BEFORE UPDATE OR DELETE ON producto_versiones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER recetas_inmutables BEFORE UPDATE OR DELETE ON receta_lineas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
