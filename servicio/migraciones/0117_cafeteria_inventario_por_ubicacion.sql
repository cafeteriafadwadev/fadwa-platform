-- INV: inventario por ubicación (bodega y cocina), traslados internos y bajas de insumos (ADR-0015).
--
-- * Cada movimiento de kardex ocurre en una ubicación. El consolidado es la suma de todas.
-- * Un traslado genera dos movimientos enlazados (sale de una, entra en la otra): el total no cambia.
-- * Se pueden crear más ubicaciones por local sin tocar la lógica; la «principal» de cada tipo es la que
--   recibe las compras (almacén) o desde la que se vende (operativa).
-- * Lo registrado antes de esta migración queda en la cocina; el primer conteo de bodega lo separa.
-- `bodega_movimientos` (0114, ADR-0012) queda como historial: ya nada escribe ahí.
-- Reversión: servicio/migraciones/reversiones/0117_cafeteria_inventario_por_ubicacion.sql.
CREATE TABLE ubicaciones (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('almacen', 'operativa')),
    principal BOOLEAN NOT NULL DEFAULT false,
    activa BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    CHECK (activa OR NOT principal)
);
CREATE UNIQUE INDEX ubicacion_principal ON ubicaciones (empresa_id, sucursal_id, tipo) WHERE principal;

INSERT INTO ubicaciones (empresa_id, sucursal_id, id, nombre, tipo, principal)
SELECT s.empresa_id, s.id, x.id, x.nombre, x.tipo, true FROM sucursales s
CROSS JOIN (VALUES ('BODEGA', 'Bodega', 'almacen'), ('COCINA', 'Cocina', 'operativa')) AS x(id, nombre, tipo);

-- Todo local nuevo nace con sus dos ubicaciones.
CREATE FUNCTION sucursal_crea_ubicaciones() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO ubicaciones (empresa_id, sucursal_id, id, nombre, tipo, principal) VALUES
        (NEW.empresa_id, NEW.id, 'BODEGA', 'Bodega', 'almacen', true),
        (NEW.empresa_id, NEW.id, 'COCINA', 'Cocina', 'operativa', true);
    RETURN NEW;
END $$;
CREATE TRIGGER sucursales_ubicaciones AFTER INSERT ON sucursales
    FOR EACH ROW EXECUTE FUNCTION sucursal_crea_ubicaciones();

CREATE TABLE traslados_inventario (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    origen_id TEXT NOT NULL,
    destino_id TEXT NOT NULL,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad > 0),
    -- Corrección autorizada por Administración por sobre lo disponible.
    excepcional BOOLEAN NOT NULL DEFAULT false,
    nota TEXT,
    anula_a TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    CONSTRAINT traslado_anulado_una_vez UNIQUE (empresa_id, anula_a),
    FOREIGN KEY (empresa_id, sucursal_id, origen_id) REFERENCES ubicaciones(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, destino_id) REFERENCES ubicaciones(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, anula_a) REFERENCES traslados_inventario(empresa_id, id),
    CHECK (origen_id <> destino_id),
    CHECK (NOT (excepcional OR anula_a IS NOT NULL) OR length(btrim(coalesce(nota, ''))) >= 10)
);
CREATE TRIGGER traslados_inventario_inmutables BEFORE UPDATE OR DELETE ON traslados_inventario
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Insumo que se perdió sin venderse (vencido, dañado), en la ubicación donde estaba.
CREATE TABLE bajas_inventario (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    ubicacion_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad > 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('vencido', 'danado')),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) > 0),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, ubicacion_id) REFERENCES ubicaciones(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);
CREATE TRIGGER bajas_inventario_inmutables BEFORE UPDATE OR DELETE ON bajas_inventario
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

ALTER TABLE movimientos_kardex DROP CONSTRAINT movimientos_kardex_causa_check;
ALTER TABLE movimientos_kardex
    ADD CONSTRAINT movimientos_kardex_causa_check CHECK (causa IN (
        'inventario_inicial', 'venta', 'entrega_virtual', 'guia_emitida', 'merma',
        'recepcion', 'liberacion_cuarentena', 'ajuste', 'reclamo', 'traslado', 'regularizacion')),
    ADD COLUMN ubicacion_id TEXT NOT NULL DEFAULT 'COCINA',
    ADD COLUMN traslado_id TEXT,
    ADD COLUMN baja_id TEXT,
    ADD CONSTRAINT kardex_ubicacion_fk FOREIGN KEY (empresa_id, sucursal_id, ubicacion_id)
        REFERENCES ubicaciones(empresa_id, sucursal_id, id),
    ADD CONSTRAINT kardex_traslado_fk FOREIGN KEY (empresa_id, traslado_id) REFERENCES traslados_inventario(empresa_id, id),
    ADD CONSTRAINT kardex_baja_fk FOREIGN KEY (empresa_id, baja_id) REFERENCES bajas_inventario(empresa_id, id),
    ADD CONSTRAINT kardex_traslado_enlazado CHECK ((causa = 'traslado') = (traslado_id IS NOT NULL));
-- El valor por defecto era solo para lo histórico: en adelante cada movimiento dice dónde ocurre.
ALTER TABLE movimientos_kardex ALTER COLUMN ubicacion_id DROP DEFAULT;
CREATE INDEX kardex_por_ubicacion ON movimientos_kardex (empresa_id, sucursal_id, insumo_id, ubicacion_id);

ALTER TABLE conteos_inventario ADD COLUMN ubicacion_id TEXT NOT NULL DEFAULT 'COCINA',
    ADD CONSTRAINT conteo_ubicacion_fk FOREIGN KEY (empresa_id, sucursal_id, ubicacion_id)
        REFERENCES ubicaciones(empresa_id, sucursal_id, id);
ALTER TABLE conteos_inventario ALTER COLUMN ubicacion_id DROP DEFAULT;

ALTER TABLE recepcion_lineas ADD COLUMN ubicacion_id TEXT;
-- Cuánto debe haber en la cocina antes de traer más de la bodega (opcional).
ALTER TABLE cafeteria_reposicion ADD COLUMN minimo_operativa NUMERIC(18,6) CHECK (minimo_operativa >= 0);
