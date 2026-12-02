-- #469: RUT y razón social a quien se emitió la factura de proveedor. El grupo factura a varias
-- #469: RUT y razón social a quien se emitió la factura de proveedor. El IVA
-- crédito solo se imputa a la empresa receptora (EMPRESA_RUT).
-- Aditiva e idempotente; los documentos ya cargados quedan con receptor NULL ("sin receptor").
ALTER TABLE documentos_proveedor ADD COLUMN IF NOT EXISTS receptor_rut TEXT;
ALTER TABLE documentos_proveedor ADD COLUMN IF NOT EXISTS receptor_razon_social TEXT;
CREATE INDEX IF NOT EXISTS idx_documentos_proveedor_receptor ON documentos_proveedor (receptor_rut);
