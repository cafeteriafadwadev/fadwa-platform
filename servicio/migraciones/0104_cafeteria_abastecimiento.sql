-- Incremento 2 · abastecimiento de cafetería: proveedores, órdenes, recepciones,
-- lotes con vencimiento, conteos con ajuste autorizado, temperaturas y facturas.
--
-- Reglas que la base sostiene:
-- * El stock solo sube por recepción física conforme (D-01, RF-032). Una factura
--   nunca escribe en el kardex.
-- * Cada entrada y salida de kardex apunta a un lote; el saldo de un lote es la
--   suma de sus movimientos. Lo que se consume sin lote disponible queda marcado
--   como excepción (DA-02), nunca bloquea la venta (D-04, RF-073 retirado).
-- * Un costo desconocido queda NULL. Nunca se reemplaza por cero.
-- * Recepciones, lotes, precios, conteos y temperaturas son de solo inserción;
--   los cambios de estado viven en tablas de eventos.

ALTER TABLE insumos
    ADD COLUMN plazo_interno_dias INTEGER CHECK (plazo_interno_dias IS NULL OR plazo_interno_dias > 0),
    ADD COLUMN activo BOOLEAN NOT NULL DEFAULT true;

CREATE TABLE proveedores (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    rut TEXT NOT NULL,
    razon_social TEXT NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, rut)
);

-- Orden de compra (RF-031): pertenece a una sociedad (empresa) y una sucursal destino.
CREATE TABLE ordenes_compra (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    proveedor_id TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'borrador'
        CHECK (estado IN ('borrador', 'aprobada', 'parcial', 'completa', 'cancelada')),
    creado_por TEXT NOT NULL,
    aprobado_por TEXT,
    motivo_cancelacion TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    CHECK (estado <> 'cancelada' OR motivo_cancelacion IS NOT NULL)
);

CREATE TABLE orden_lineas (
    empresa_id TEXT NOT NULL,
    orden_id TEXT NOT NULL,
    linea INTEGER NOT NULL,
    insumo_id TEXT NOT NULL,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad > 0),
    precio_unitario_clp NUMERIC(18,6) CHECK (precio_unitario_clp IS NULL OR precio_unitario_clp >= 0),
    PRIMARY KEY (empresa_id, orden_id, linea),
    UNIQUE (empresa_id, orden_id, insumo_id),
    FOREIGN KEY (empresa_id, orden_id) REFERENCES ordenes_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);

-- Recepción física (RF-032, RF-023). Una por llegada de mercadería; la clave de
-- idempotencia evita registrar dos veces la misma llegada.
CREATE TABLE recepciones (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    proveedor_id TEXT NOT NULL,
    orden_id TEXT,
    fecha_recepcion DATE NOT NULL,
    guia_o_documento TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, orden_id) REFERENCES ordenes_compra(empresa_id, sucursal_id, id)
);

-- Lote: lo recibido conforme de un insumo en una recepción (o el inventario inicial).
-- fecha_limite = la más restrictiva entre vencimiento del proveedor y plazo interno.
CREATE TABLE lotes (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    recepcion_id TEXT,
    lote_proveedor TEXT,
    fecha_recepcion DATE NOT NULL,
    elaboracion_proveedor DATE,
    vencimiento_proveedor DATE,
    fecha_limite DATE,
    unidades_compra NUMERIC(18,6),
    factor_conversion NUMERIC(18,6) NOT NULL DEFAULT 1 CHECK (factor_conversion > 0),
    costo_unitario_clp NUMERIC(18,6) CHECK (costo_unitario_clp IS NULL OR costo_unitario_clp >= 0),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, recepcion_id) REFERENCES recepciones(empresa_id, sucursal_id, id)
);
CREATE INDEX lotes_fefo ON lotes (empresa_id, sucursal_id, insumo_id, fecha_limite NULLS LAST, fecha_recepcion, id);

-- Estado del lote como eventos (cuarentena, bloqueo, liberación). El último manda.
CREATE TABLE lote_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    lote_id TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('disponible', 'cuarentena', 'bloqueado')),
    motivo TEXT NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES lotes(empresa_id, id)
);

CREATE TABLE recepcion_lineas (
    empresa_id TEXT NOT NULL,
    recepcion_id TEXT NOT NULL,
    linea INTEGER NOT NULL,
    insumo_id TEXT NOT NULL,
    orden_linea INTEGER,
    cantidad_recibida NUMERIC(18,6) NOT NULL CHECK (cantidad_recibida >= 0),
    cantidad_conforme NUMERIC(18,6) NOT NULL CHECK (cantidad_conforme >= 0),
    cantidad_rechazada NUMERIC(18,6) NOT NULL DEFAULT 0 CHECK (cantidad_rechazada >= 0),
    cantidad_cuarentena NUMERIC(18,6) NOT NULL DEFAULT 0 CHECK (cantidad_cuarentena >= 0),
    lote_id TEXT,
    lote_cuarentena_id TEXT,
    motivo TEXT,
    PRIMARY KEY (empresa_id, recepcion_id, linea),
    FOREIGN KEY (empresa_id, recepcion_id) REFERENCES recepciones(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES lotes(empresa_id, id),
    FOREIGN KEY (empresa_id, lote_cuarentena_id) REFERENCES lotes(empresa_id, id),
    CHECK (cantidad_conforme + cantidad_rechazada + cantidad_cuarentena = cantidad_recibida),
    CHECK ((cantidad_rechazada + cantidad_cuarentena) = 0 OR motivo IS NOT NULL)
);

-- Historial de precios de compra (RF-025): el vigente es el último comparable.
CREATE TABLE precios_compra (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    proveedor_id TEXT,
    costo_unitario_clp NUMERIC(18,6) NOT NULL CHECK (costo_unitario_clp >= 0),
    origen TEXT NOT NULL CHECK (origen IN ('recepcion', 'factura', 'cotizacion')),
    referencia TEXT NOT NULL,
    vigente_desde TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id)
);
CREATE INDEX precios_vigentes ON precios_compra (empresa_id, insumo_id, vigente_desde DESC, id DESC);

-- Conteo físico (RF-024): quien cuenta registra; solo Administración aprueba y ajusta.
CREATE TABLE conteos_inventario (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    cantidad_fisica NUMERIC(18,6) NOT NULL CHECK (cantidad_fisica >= 0),
    saldo_sistema NUMERIC(18,6) NOT NULL,
    causa TEXT NOT NULL,
    registrado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);

CREATE TABLE ajustes_inventario (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    conteo_id TEXT NOT NULL,
    decision TEXT NOT NULL CHECK (decision IN ('aprobado', 'rechazado')),
    cantidad NUMERIC(18,6) NOT NULL,
    costo_gerencial_clp NUMERIC(18,6),
    motivo TEXT NOT NULL,
    autorizado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    CONSTRAINT un_ajuste_por_conteo UNIQUE (empresa_id, conteo_id),
    FOREIGN KEY (empresa_id, conteo_id) REFERENCES conteos_inventario(empresa_id, id)
);

-- Kardex: cada movimiento puede apuntar a su lote y a su origen de abastecimiento.
ALTER TABLE movimientos_kardex DROP CONSTRAINT movimientos_kardex_causa_check;
ALTER TABLE movimientos_kardex
    ADD CONSTRAINT movimientos_kardex_causa_check CHECK (causa IN (
        'inventario_inicial', 'venta', 'entrega_virtual', 'guia_emitida', 'merma',
        'recepcion', 'liberacion_cuarentena', 'ajuste', 'reclamo')),
    ADD COLUMN lote_id TEXT,
    ADD COLUMN recepcion_id TEXT,
    ADD COLUMN ajuste_id TEXT,
    ADD COLUMN sin_lote BOOLEAN NOT NULL DEFAULT false,
    ADD CONSTRAINT kardex_lote_fk FOREIGN KEY (empresa_id, lote_id) REFERENCES lotes(empresa_id, id),
    ADD CONSTRAINT kardex_recepcion_fk FOREIGN KEY (empresa_id, recepcion_id) REFERENCES recepciones(empresa_id, id),
    ADD CONSTRAINT kardex_ajuste_fk FOREIGN KEY (empresa_id, ajuste_id) REFERENCES ajustes_inventario(empresa_id, id),
    -- Una entrada siempre tiene lote; una salida sin lote queda marcada como excepción.
    ADD CONSTRAINT kardex_lote_o_excepcion CHECK (lote_id IS NOT NULL OR sin_lote OR causa = 'inventario_inicial') NOT VALID;
CREATE INDEX kardex_por_lote ON movimientos_kardex (empresa_id, lote_id);
-- Reprocesar una recepción no duplica la entrada (RF-032: «reprocesar conserva el saldo»).
CREATE UNIQUE INDEX kardex_entrada_unica_por_lote ON movimientos_kardex (empresa_id, lote_id, causa)
    WHERE causa IN ('recepcion', 'liberacion_cuarentena');

-- Temperaturas (RF-023): fuera de rango sin acción correctiva es una excepción visible.
CREATE TABLE registros_temperatura (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    equipo TEXT NOT NULL,
    alimento TEXT,
    temporada TEXT NOT NULL CHECK (temporada IN ('invierno', 'verano')),
    temperatura_c NUMERIC(5,2) NOT NULL,
    minimo_c NUMERIC(5,2) NOT NULL,
    maximo_c NUMERIC(5,2) NOT NULL,
    fuera_de_rango BOOLEAN NOT NULL,
    accion_correctiva TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    CHECK (minimo_c <= maximo_c),
    CHECK (fuera_de_rango = (temperatura_c < minimo_c OR temperatura_c > maximo_c))
);

-- Factura de compra (RF-032, RF-070): se concilia contra orden y recepciones; no mueve stock.
CREATE TABLE facturas_compra (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    proveedor_id TEXT NOT NULL,
    tipo_dte INTEGER NOT NULL,
    folio TEXT NOT NULL,
    fecha_emision DATE,
    orden_id TEXT,
    monto_neto_clp BIGINT,
    iva_clp BIGINT,
    monto_total_clp BIGINT,
    origen TEXT NOT NULL CHECK (origen IN ('xml', 'manual')),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    CONSTRAINT factura_unica UNIQUE (empresa_id, proveedor_id, tipo_dte, folio),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    FOREIGN KEY (empresa_id, orden_id) REFERENCES ordenes_compra(empresa_id, id)
);

CREATE TABLE factura_lineas (
    empresa_id TEXT NOT NULL,
    factura_id TEXT NOT NULL,
    linea INTEGER NOT NULL,
    descripcion TEXT NOT NULL,
    insumo_id TEXT,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad > 0),
    precio_unitario_clp NUMERIC(18,6),
    PRIMARY KEY (empresa_id, factura_id, linea),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);

-- Diferencias de conciliación con responsable hasta su aprobación (RF-032).
CREATE TABLE diferencias_abastecimiento (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    orden_id TEXT,
    factura_id TEXT,
    insumo_id TEXT,
    tipo TEXT NOT NULL CHECK (tipo IN ('faltante', 'excedente', 'precio', 'sin_orden', 'sin_insumo', 'rechazo')),
    esperado NUMERIC(18,6),
    observado NUMERIC(18,6),
    responsable TEXT NOT NULL,
    estado TEXT NOT NULL DEFAULT 'abierta' CHECK (estado IN ('abierta', 'aprobada')),
    aprobado_por TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, orden_id) REFERENCES ordenes_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_compra(empresa_id, id),
    CHECK (estado = 'abierta' OR aprobado_por IS NOT NULL)
);

-- Evidencia de solo inserción.
CREATE TRIGGER recepciones_inmutables BEFORE UPDATE OR DELETE ON recepciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER recepcion_lineas_inmutables BEFORE UPDATE OR DELETE ON recepcion_lineas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER lotes_inmutables BEFORE UPDATE OR DELETE ON lotes
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER lote_eventos_inmutables BEFORE UPDATE OR DELETE ON lote_eventos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER precios_compra_inmutables BEFORE UPDATE OR DELETE ON precios_compra
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER conteos_inmutables BEFORE UPDATE OR DELETE ON conteos_inventario
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER ajustes_inmutables BEFORE UPDATE OR DELETE ON ajustes_inventario
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER temperaturas_inmutables BEFORE UPDATE OR DELETE ON registros_temperatura
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER factura_lineas_inmutables BEFORE UPDATE OR DELETE ON factura_lineas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
