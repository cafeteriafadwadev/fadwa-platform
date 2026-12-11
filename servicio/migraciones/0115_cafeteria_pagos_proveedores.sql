-- Incremento 3 · cuentas por pagar y pagos a proveedores (RF-034, ADR-0013).
--
-- Lo que se debe por una factura = total − notas de crédito − pagos aplicados y no anulados. Nunca se
-- guarda: se calcula. Un pago puede cubrir varias facturas; lo que no se aplica es un anticipo a favor.
-- El sistema solo registra pagos ya hechos: no transfiere dinero ni mueve la caja.
-- Reversión: servicio/migraciones/reversiones/0115_cafeteria_pagos_proveedores.sql.
ALTER TABLE facturas_compra ADD COLUMN fecha_vencimiento DATE;

CREATE TABLE pagos_proveedor (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    proveedor_id TEXT NOT NULL,
    fecha DATE NOT NULL,
    medio TEXT NOT NULL CHECK (medio IN ('transferencia', 'cheque', 'efectivo', 'tarjeta')),
    comprobante TEXT NOT NULL CHECK (length(btrim(comprobante)) > 0),
    monto_clp BIGINT NOT NULL CHECK (monto_clp > 0),
    nota TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id)
);
CREATE INDEX pagos_proveedor_por_proveedor ON pagos_proveedor (empresa_id, proveedor_id);

CREATE TABLE pagos_proveedor_aplicaciones (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    pago_id TEXT NOT NULL,
    factura_id TEXT NOT NULL,
    monto_clp BIGINT NOT NULL CHECK (monto_clp > 0),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, pago_id) REFERENCES pagos_proveedor(empresa_id, id),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_compra(empresa_id, id)
);
CREATE INDEX pagos_aplicaciones_factura ON pagos_proveedor_aplicaciones (empresa_id, factura_id);
CREATE INDEX pagos_aplicaciones_pago ON pagos_proveedor_aplicaciones (empresa_id, pago_id);

-- Un pago mal anotado se anula con motivo (y se anota de nuevo): nunca se borra ni se cambia.
CREATE TABLE pagos_proveedor_anulaciones (
    empresa_id TEXT NOT NULL,
    pago_id TEXT NOT NULL,
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) >= 10),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, pago_id),
    FOREIGN KEY (empresa_id, pago_id) REFERENCES pagos_proveedor(empresa_id, id)
);

CREATE TRIGGER pagos_proveedor_inmutables BEFORE UPDATE OR DELETE ON pagos_proveedor
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER pagos_proveedor_aplicaciones_inmutables BEFORE UPDATE OR DELETE ON pagos_proveedor_aplicaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER pagos_proveedor_anulaciones_inmutables BEFORE UPDATE OR DELETE ON pagos_proveedor_anulaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
