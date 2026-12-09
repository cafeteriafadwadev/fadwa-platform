-- Incremento 2 · orden de compra sugerida por reposición (pedido de Gerencia del 2026-12-09).
--
-- Por sucursal e insumo se configura un mínimo y un nivel ideal (en la unidad del insumo), cuántas
-- unidades del insumo trae una unidad de compra, el camino del pedido y el proveedor habitual:
--   directo: el administrador del local pide al proveedor (pastelería: Suk, Bidfood...) e informa a
--            contabilidad; la orden queda aprobada al autorizarla.
--   compras: el pedido autorizado le llega al encargado de compras (Enrique) por la plataforma (verduras,
--            congelados...). Él lo recibe para comprarlo: no lo aprueba ni lo convierte.
-- En ambos caminos, contabilidad queda informada en el mismo momento de la autorización.
-- La sugerencia no se guarda: se calcula con el saldo (lo que llegó menos lo que se usó) y lo ya
-- pedido. Lo que se guarda es lo que el administrador autoriza, con lo sugerido al lado.
CREATE TABLE cafeteria_reposicion (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    minimo NUMERIC(18,6) NOT NULL CHECK (minimo >= 0),
    objetivo NUMERIC(18,6) NOT NULL CHECK (objetivo > 0),
    factor_compra NUMERIC(18,6) NOT NULL DEFAULT 1 CHECK (factor_compra > 0),
    canal TEXT NOT NULL CHECK (canal IN ('directo', 'compras')),
    proveedor_id TEXT,
    actualizado_por TEXT NOT NULL,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, sucursal_id, insumo_id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, insumo_id) REFERENCES insumos(empresa_id, id),
    FOREIGN KEY (empresa_id, proveedor_id) REFERENCES proveedores(empresa_id, id),
    CONSTRAINT reposicion_objetivo_sobre_minimo CHECK (objetivo >= minimo),
    CONSTRAINT reposicion_directa_con_proveedor CHECK (canal <> 'directo' OR proveedor_id IS NOT NULL)
);

-- De dónde viene cada pedido: escrito a mano o desde la sugerencia, y por qué camino.
-- 'autorizada': pedido al encargado de compras ya aprobado por el administrador del local (nace así).
ALTER TABLE solicitudes_compra
    ADD COLUMN origen TEXT NOT NULL DEFAULT 'manual' CHECK (origen IN ('manual', 'sugerida'));
ALTER TABLE solicitudes_compra DROP CONSTRAINT solicitudes_compra_estado_check;
ALTER TABLE solicitudes_compra ADD CONSTRAINT solicitudes_compra_estado_check
    CHECK (estado IN ('pendiente', 'convertida', 'rechazada', 'autorizada'));
ALTER TABLE ordenes_compra
    ADD COLUMN canal TEXT NOT NULL DEFAULT 'compras' CHECK (canal IN ('directo', 'compras')),
    ADD COLUMN origen TEXT NOT NULL DEFAULT 'manual' CHECK (origen IN ('manual', 'sugerida'));
-- Lo sugerido junto a lo autorizado, para ver cuánto se cambió.
ALTER TABLE solicitud_lineas ADD COLUMN cantidad_sugerida NUMERIC(18,6);
ALTER TABLE orden_lineas ADD COLUMN cantidad_sugerida NUMERIC(18,6);

-- Encargado de compras (Enrique): recibe los pedidos autorizados; no aprueba.
ALTER TABLE membresias DROP CONSTRAINT IF EXISTS membresias_rol_check;
ALTER TABLE membresias ADD CONSTRAINT membresias_rol_check
    CHECK (rol IN ('caja', 'produccion', 'bodega', 'administracion', 'finanzas', 'gerencia', 'auditoria', 'compras'));
