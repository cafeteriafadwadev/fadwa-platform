-- Incremento 2 · reclamo al proveedor y nota de crédito (RF-033).
-- Un reclamo nace de una factura (y, si se quiere, de la diferencia que lo motiva) con un monto y un
-- motivo; se cierra solo cuando el proveedor emite la nota de crédito que lo cubre o cuando
-- Administración desiste con motivo. La nota de crédito (DTE 61) rebaja lo que se le debe a la
-- factura que refiere, nunca más que su total, y no mueve inventario: lo devuelto ya salió por el
-- rechazo en la recepción (D-01, igual que la factura).
CREATE TABLE reclamos_compra (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    factura_id TEXT NOT NULL,
    diferencia_id TEXT,
    monto_clp BIGINT NOT NULL CHECK (monto_clp > 0),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) > 0),
    estado TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'acreditado', 'desistido')),
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    cerrado_por TEXT,
    cerrado_en TIMESTAMPTZ,
    motivo_cierre TEXT,
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, diferencia_id) REFERENCES diferencias_abastecimiento(empresa_id, id),
    CONSTRAINT reclamo_cerrado_con_responsable CHECK (estado = 'abierto' OR (cerrado_por IS NOT NULL AND cerrado_en IS NOT NULL)),
    CONSTRAINT reclamo_desistido_con_motivo CHECK (estado <> 'desistido' OR length(btrim(coalesce(motivo_cierre, ''))) > 0)
);
-- Una diferencia se reclama una sola vez mientras el reclamo siga abierto o acreditado.
CREATE UNIQUE INDEX reclamo_por_diferencia ON reclamos_compra (empresa_id, diferencia_id)
    WHERE diferencia_id IS NOT NULL AND estado <> 'desistido';
CREATE INDEX reclamos_por_factura ON reclamos_compra (empresa_id, factura_id);

CREATE TABLE notas_credito_compra (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    proveedor_id TEXT NOT NULL,
    folio TEXT NOT NULL,
    fecha_emision DATE,
    factura_id TEXT NOT NULL,
    reclamo_id TEXT,
    monto_neto_clp BIGINT,
    iva_clp BIGINT,
    monto_total_clp BIGINT NOT NULL CHECK (monto_total_clp > 0),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) > 0),
    origen TEXT NOT NULL CHECK (origen IN ('xml', 'manual')),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    CONSTRAINT nota_credito_unica UNIQUE (empresa_id, proveedor_id, folio),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, reclamo_id) REFERENCES reclamos_compra(empresa_id, id)
);
CREATE INDEX notas_credito_por_factura ON notas_credito_compra (empresa_id, factura_id);
CREATE TRIGGER notas_credito_compra_inmutables BEFORE UPDATE OR DELETE ON notas_credito_compra
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Un reclamo cerrado no se reabre ni cambia; uno abierto solo cambia su estado de cierre.
CREATE FUNCTION reclamo_compra_cierre_unico() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR OLD.estado <> 'abierto' THEN
        RAISE EXCEPTION 'reclamo % cerrado: no se modifica', OLD.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF (NEW.empresa_id, NEW.id, NEW.factura_id, NEW.diferencia_id, NEW.monto_clp, NEW.motivo, NEW.creado_por, NEW.creado_en)
       IS DISTINCT FROM
       (OLD.empresa_id, OLD.id, OLD.factura_id, OLD.diferencia_id, OLD.monto_clp, OLD.motivo, OLD.creado_por, OLD.creado_en) THEN
        RAISE EXCEPTION 'reclamo %: solo cambia su cierre', OLD.id USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER reclamos_compra_cierre BEFORE UPDATE OR DELETE ON reclamos_compra
    FOR EACH ROW EXECUTE FUNCTION reclamo_compra_cierre_unico();
