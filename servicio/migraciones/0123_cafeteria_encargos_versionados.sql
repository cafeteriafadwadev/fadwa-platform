-- Incremento 2 · encargos de compra versionados (RF-076, D-07, D-08, CP-C01.03, ADR-0021).
--
-- Una autorización del administrador del local reparte lo pedido en encargos vinculados: órdenes directas a cada
-- proveedor y un pedido al encargado de compras (Enrique). Desde la cafetería, con permiso, se puede cambiar la cantidad
-- y el proveedor de cada línea sin aprobación adicional. Las líneas autorizadas no se borran ni se editan: cada cambio
-- crea una versión nueva del encargo, que reemplaza a la anterior, y queda la revisión con quién, cuándo, por qué y qué
-- cambió. El destinatario recibe la versión nueva.
ALTER TABLE ordenes_compra ADD COLUMN autorizacion_id TEXT, ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1);
ALTER TABLE solicitudes_compra ADD COLUMN autorizacion_id TEXT, ADD COLUMN version INTEGER NOT NULL DEFAULT 1 CHECK (version >= 1);
CREATE INDEX ordenes_compra_autorizacion ON ordenes_compra (empresa_id, autorizacion_id) WHERE autorizacion_id IS NOT NULL;
CREATE INDEX solicitudes_compra_autorizacion ON solicitudes_compra (empresa_id, autorizacion_id) WHERE autorizacion_id IS NOT NULL;

-- Revisión: `anterior` es la versión reemplazada (nula si el encargo nace por un cambio de proveedor) y `nuevo` la que
-- la reemplaza (nula si todas sus líneas pasaron a otro encargo). Tipo: 'orden' (directa al proveedor) o 'pedido'
-- (al encargado de compras). Solo inserción.
CREATE TABLE encargo_revisiones (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    autorizacion_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('orden', 'pedido')),
    anterior_id TEXT,
    nuevo_id TEXT,
    version INTEGER NOT NULL CHECK (version >= 1),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) > 0),
    cambios JSONB NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, tipo, anterior_id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    CHECK (anterior_id IS NOT NULL OR nuevo_id IS NOT NULL)
);
CREATE INDEX encargo_revisiones_autorizacion ON encargo_revisiones (empresa_id, autorizacion_id);
CREATE TRIGGER encargo_revisiones_inmutables BEFORE UPDATE OR DELETE ON encargo_revisiones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
