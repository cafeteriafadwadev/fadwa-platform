-- RF-050 / RF-004 (ADR-0019 fase 3): pedido público recibido desde el borde landing.
-- El pedido vive en el núcleo real (cuentas, líneas, unidades, comandas). Esta tabla solo liga un
-- token opaco (lo único que conoce el cliente) con la cuenta y la revisión de carta que vio.
-- Solo inserción: el estado del pedido se deriva de las unidades de consumo, nunca se guarda aquí.

CREATE TABLE pedidos_publicos (
    empresa_id TEXT NOT NULL,
    token TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    catalogo_revision INTEGER NOT NULL CHECK (catalogo_revision > 0),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, token),
    UNIQUE (empresa_id, cuenta_id),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id) REFERENCES cuentas(empresa_id, sucursal_id, id)
);

CREATE TRIGGER pedidos_publicos_inmutables BEFORE UPDATE OR DELETE ON pedidos_publicos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
