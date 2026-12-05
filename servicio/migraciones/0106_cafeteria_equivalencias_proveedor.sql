-- Equivalencias entre el ítem que factura un proveedor (código o nombre del XML del SII) y el insumo
-- de la cafetería (RF-070). De solo inserción: la equivalencia vigente es la última por ítem, y el
-- historial muestra quién la cambió.
CREATE TABLE cafeteria_equivalencias_proveedor (
    empresa_id TEXT NOT NULL,
    id BIGSERIAL,
    proveedor_id TEXT NOT NULL,
    item TEXT NOT NULL CHECK (length(item) BETWEEN 1 AND 120),
    insumo_id TEXT NOT NULL,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);
CREATE INDEX cafeteria_equivalencias_por_item ON cafeteria_equivalencias_proveedor (empresa_id, proveedor_id, item, id DESC);
CREATE TRIGGER cafeteria_equivalencias_inmutables BEFORE UPDATE OR DELETE ON cafeteria_equivalencias_proveedor
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Una línea de factura sin insumo guarda qué ítem era, para poder asociarlo después.
ALTER TABLE diferencias_abastecimiento
    ADD COLUMN factura_linea INTEGER,
    ADD COLUMN item TEXT,
    ADD COLUMN descripcion TEXT;
