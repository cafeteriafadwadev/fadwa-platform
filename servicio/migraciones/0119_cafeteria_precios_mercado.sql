-- RF-075 (D-06, CP-C01.02, ADR-0017): precio pagado contra precio de mercado y cotizaciones por proveedor.
-- * Cada local compara con su localidad (Chillán al empezar). Una referencia de otra localidad no cuenta.
-- * Precios de mercado, cotizaciones y precios pagados se guardan por separado. Se comparan por unidad del
--   insumo y sin IVA. Una referencia no cambia costos ni precios de venta.
-- * Todo es de solo inserción: una referencia más nueva del mismo comercio reemplaza a la anterior al comparar.

ALTER TABLE sucursales ADD COLUMN localidad TEXT NOT NULL DEFAULT 'Chillán';

CREATE TABLE precios_mercado (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    localidad TEXT NOT NULL,
    comercio TEXT NOT NULL CHECK (length(btrim(comercio)) > 0),
    producto TEXT NOT NULL CHECK (length(btrim(producto)) > 0),
    precio_clp NUMERIC(18,2) NOT NULL CHECK (precio_clp > 0),
    -- Cuánto trae lo que cuesta `precio_clp`, en la unidad del insumo (1 L de leche = 1000 ml).
    contenido NUMERIC(18,6) NOT NULL CHECK (contenido > 0),
    incluye_iva BOOLEAN NOT NULL DEFAULT true,
    tipo_precio TEXT NOT NULL CHECK (tipo_precio IN ('vigente', 'oferta', 'regular')),
    fecha_consulta DATE NOT NULL,
    fuente TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);
CREATE INDEX precios_mercado_vigentes ON precios_mercado (empresa_id, insumo_id, localidad, comercio, fecha_consulta DESC, creado_en DESC);
CREATE TRIGGER precios_mercado_inmutables BEFORE UPDATE OR DELETE ON precios_mercado
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE cotizaciones_proveedor (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    proveedor_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    precio_clp NUMERIC(18,2) NOT NULL CHECK (precio_clp > 0),
    contenido NUMERIC(18,6) NOT NULL CHECK (contenido > 0),
    incluye_iva BOOLEAN NOT NULL DEFAULT false,
    fecha DATE NOT NULL,
    vigente_hasta DATE,
    nota TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    CHECK (vigente_hasta IS NULL OR vigente_hasta >= fecha)
);
CREATE INDEX cotizaciones_por_insumo ON cotizaciones_proveedor (empresa_id, insumo_id, fecha DESC, creado_en DESC);
CREATE TRIGGER cotizaciones_inmutables BEFORE UPDATE OR DELETE ON cotizaciones_proveedor
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
