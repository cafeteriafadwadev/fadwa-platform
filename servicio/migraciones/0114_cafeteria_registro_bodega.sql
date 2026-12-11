-- Registro de bodega (pedido de Gerencia, 2026-12-10; ADR-0012).
--
-- La bodega guarda los insumos envasados (no frutas, verduras ni masa de fajitas). Se anota lo que entra
-- (al recibir la compra) y lo que cualquier trabajador saca para usar. No hay devoluciones.
-- Es un registro aparte del inventario: sacar de bodega NO descuenta el kardex, porque el consumo ya se
-- descuenta al vender según la receta; hacerlo aquí lo descontaría dos veces.
-- Reversión: servicio/migraciones/reversiones/0114_cafeteria_registro_bodega.sql.
ALTER TABLE insumos ADD COLUMN se_guarda_en_bodega BOOLEAN NOT NULL DEFAULT true;

CREATE TABLE bodega_movimientos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('ingreso', 'salida', 'conteo')),
    -- En la unidad del insumo, con signo: entra positivo, sale negativo.
    cantidad NUMERIC(18,6) NOT NULL CHECK (cantidad <> 0),
    envases NUMERIC(18,6) CHECK (envases > 0),
    recepcion_id TEXT,
    nota TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, recepcion_id) REFERENCES recepciones(empresa_id, id),
    CHECK (tipo <> 'ingreso' OR (cantidad > 0 AND recepcion_id IS NOT NULL)),
    CHECK (tipo <> 'salida' OR cantidad < 0),
    CHECK (tipo <> 'conteo' OR length(btrim(coalesce(nota, ''))) > 0)
);
CREATE INDEX bodega_movimientos_insumo ON bodega_movimientos (empresa_id, sucursal_id, insumo_id);
CREATE TRIGGER bodega_movimientos_inmutables BEFORE UPDATE OR DELETE ON bodega_movimientos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Pedido al encargado de compras que ya llegó: deja de contar como «ya pedido» en la compra sugerida y
-- sale de su bandeja. La solicitud misma no cambia (es inmutable una vez resuelta).
CREATE TABLE pedidos_compras_recibidos (
    empresa_id TEXT NOT NULL,
    solicitud_id TEXT NOT NULL,
    recepcion_id TEXT NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, solicitud_id),
    FOREIGN KEY (empresa_id, solicitud_id) REFERENCES solicitudes_compra(empresa_id, id),
    FOREIGN KEY (empresa_id, recepcion_id) REFERENCES recepciones(empresa_id, id)
);
CREATE TRIGGER pedidos_compras_recibidos_inmutables BEFORE UPDATE OR DELETE ON pedidos_compras_recibidos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
