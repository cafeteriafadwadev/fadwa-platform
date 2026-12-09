-- Incremento 2 · solicitud de compra previa a la orden (RF-031) y conversión de unidades de la
-- factura del proveedor (RF-070).
--
-- Bodega o cocina piden insumos con una solicitud; Administración la convierte en una orden de compra
-- (eligiendo proveedor y precios) o la rechaza con motivo. Crear una orden sin solicitud sigue
-- permitido: la solicitud ordena el pedido, no lo bloquea.
CREATE TABLE solicitudes_compra (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'convertida', 'rechazada')),
    solicitado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    orden_id TEXT,
    resuelto_por TEXT,
    resuelto_en TIMESTAMPTZ,
    motivo_rechazo TEXT,
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, orden_id) REFERENCES ordenes_compra(empresa_id, id),
    CONSTRAINT solicitud_resuelta_con_responsable CHECK (estado = 'pendiente' OR (resuelto_por IS NOT NULL AND resuelto_en IS NOT NULL)),
    CONSTRAINT solicitud_convertida_con_orden CHECK (estado <> 'convertida' OR orden_id IS NOT NULL),
    CONSTRAINT solicitud_rechazada_con_motivo CHECK (estado <> 'rechazada' OR length(btrim(coalesce(motivo_rechazo, ''))) > 0)
);
CREATE INDEX solicitudes_pendientes ON solicitudes_compra (empresa_id, sucursal_id) WHERE estado = 'pendiente';

CREATE TABLE solicitud_lineas (
    empresa_id TEXT NOT NULL,
    solicitud_id TEXT NOT NULL,
    linea INTEGER NOT NULL,
    insumo_id TEXT NOT NULL,
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad > 0),
    PRIMARY KEY (empresa_id, solicitud_id, linea),
    UNIQUE (empresa_id, solicitud_id, insumo_id),
    FOREIGN KEY (empresa_id, solicitud_id) REFERENCES solicitudes_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id)
);
CREATE TRIGGER solicitud_lineas_inmutables BEFORE UPDATE OR DELETE ON solicitud_lineas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Una solicitud resuelta no cambia; una pendiente solo cambia su resolución.
CREATE FUNCTION solicitud_compra_resolucion_unica() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR OLD.estado <> 'pendiente' THEN
        RAISE EXCEPTION 'solicitud % resuelta: no se modifica', OLD.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (NEW.empresa_id, NEW.id, NEW.sucursal_id, NEW.motivo, NEW.solicitado_por, NEW.creado_en)
       IS DISTINCT FROM (OLD.empresa_id, OLD.id, OLD.sucursal_id, OLD.motivo, OLD.solicitado_por, OLD.creado_en) THEN
        RAISE EXCEPTION 'solicitud %: solo cambia su resolución', OLD.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER solicitudes_compra_resolucion BEFORE UPDATE OR DELETE ON solicitudes_compra
    FOR EACH ROW EXECUTE FUNCTION solicitud_compra_resolucion_unica();

ALTER TABLE ordenes_compra ADD COLUMN solicitud_id TEXT;
ALTER TABLE ordenes_compra ADD CONSTRAINT orden_desde_solicitud
    FOREIGN KEY (empresa_id, solicitud_id) REFERENCES solicitudes_compra(empresa_id, id);

-- Conversión de unidades: el proveedor factura en su unidad (caja, kilo) y la bodega recibe en la
-- unidad de compra de la orden. La equivalencia del ítem guarda cuántas unidades de compra trae una
-- unidad facturada; la línea de factura conserva la cantidad, la unidad y el precio del documento.
ALTER TABLE cafeteria_equivalencias_proveedor
    ADD COLUMN factor NUMERIC(18,6) NOT NULL DEFAULT 1 CHECK (factor > 0);
ALTER TABLE factura_lineas
    ADD COLUMN cantidad_documento NUMERIC(18,6),
    ADD COLUMN unidad_documento TEXT,
    ADD COLUMN precio_documento_clp NUMERIC(18,6),
    ADD COLUMN factor NUMERIC(18,6) NOT NULL DEFAULT 1 CHECK (factor > 0);
-- Una línea sin insumo que se asocia después guarda el factor elegido al asociarla.
ALTER TABLE diferencias_abastecimiento
    ADD COLUMN factor NUMERIC(18,6) CHECK (factor IS NULL OR factor > 0);
