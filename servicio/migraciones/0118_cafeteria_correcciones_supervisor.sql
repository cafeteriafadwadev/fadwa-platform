-- RF-071 (D-02, CP-05.07, ADR-0016): correcciones de supervisor.
-- * Solo un supervisor autorizado (rol `supervisor`, asignado por sucursal o para toda la empresa) rebaja el
--   importe reconocido de una factura en la conciliación interna y corrige cantidades ya recibidas.
-- * Nada se edita: cada corrección guarda valor anterior y nuevo, motivo, usuario y fecha. La de cantidad
--   deja un movimiento compensatorio en el kardex vinculado a ella; el movimiento original no cambia.
-- * El documento tributario no cambia: su ajuste se gestiona con el proveedor (nota de crédito, RF-033).

ALTER TABLE membresias DROP CONSTRAINT IF EXISTS membresias_rol_check;
ALTER TABLE membresias ADD CONSTRAINT membresias_rol_check
    CHECK (rol IN ('caja', 'produccion', 'bodega', 'administracion', 'finanzas', 'gerencia', 'auditoria', 'compras',
                   'supervisor'));

-- Corrección de lo recibido conforme en una línea de recepción, en unidades de compra.
CREATE TABLE correcciones_recepcion (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    recepcion_id TEXT NOT NULL,
    linea INTEGER NOT NULL,
    insumo_id TEXT NOT NULL,
    anterior NUMERIC(18,6) NOT NULL CHECK (anterior >= 0),
    nueva NUMERIC(18,6) NOT NULL CHECK (nueva >= 0),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) >= 10),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, recepcion_id, linea) REFERENCES recepcion_lineas(empresa_id, recepcion_id, linea),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    CHECK (nueva <> anterior)
);
CREATE INDEX correcciones_por_linea ON correcciones_recepcion (empresa_id, recepcion_id, linea, creado_en);
CREATE TRIGGER correcciones_recepcion_inmutables BEFORE UPDATE OR DELETE ON correcciones_recepcion
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Rebaja del importe reconocido de una factura (solo a la baja; nunca bajo cero).
CREATE TABLE correcciones_importe (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    factura_id TEXT NOT NULL,
    anterior_clp BIGINT NOT NULL CHECK (anterior_clp >= 0),
    nuevo_clp BIGINT NOT NULL CHECK (nuevo_clp >= 0),
    motivo TEXT NOT NULL CHECK (length(btrim(motivo)) >= 10),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, factura_id) REFERENCES facturas_compra(empresa_id, id),
    CHECK (nuevo_clp < anterior_clp)
);
CREATE INDEX correcciones_por_factura ON correcciones_importe (empresa_id, factura_id, creado_en);
CREATE TRIGGER correcciones_importe_inmutables BEFORE UPDATE OR DELETE ON correcciones_importe
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- El movimiento compensatorio queda vinculado a su corrección.
ALTER TABLE movimientos_kardex DROP CONSTRAINT movimientos_kardex_causa_check;
ALTER TABLE movimientos_kardex
    ADD CONSTRAINT movimientos_kardex_causa_check CHECK (causa IN (
        'inventario_inicial', 'venta', 'entrega_virtual', 'guia_emitida', 'merma',
        'recepcion', 'liberacion_cuarentena', 'ajuste', 'reclamo', 'traslado', 'regularizacion', 'correccion')),
    ADD COLUMN correccion_id TEXT,
    ADD CONSTRAINT kardex_correccion_fk FOREIGN KEY (empresa_id, correccion_id) REFERENCES correcciones_recepcion(empresa_id, id),
    ADD CONSTRAINT kardex_correccion_enlazada CHECK ((causa = 'correccion') = (correccion_id IS NOT NULL));
