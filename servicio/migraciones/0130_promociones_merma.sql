-- RF-082 / SDD-14 (CA-14.07): promociones y merma. Una propuesta de descuento o combo se calcula sobre stock APTO (lote disponible,
-- con fecha límite conocida y no vencida), con el margen mínimo aprobado por Gerencia, y guarda su simulación, los lotes usados, el
-- margen y la decisión. Aprobar o activar NO modifica la carta ni los precios: la publicación real es otro flujo (RF-010).
-- `promociones` lleva el estado vigente (se actualiza); la política, los ítems, los lotes y los eventos son de solo inserción.

CREATE TABLE promocion_politicas (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    margen_minimo_pct NUMERIC(5,2) NOT NULL CHECK (margen_minimo_pct >= 0 AND margen_minimo_pct < 100),
    ventana_dias INTEGER NOT NULL CHECK (ventana_dias BETWEEN 1 AND 60),
    aprobado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX promocion_politicas_vigente ON promocion_politicas (empresa_id, id DESC);
CREATE TRIGGER promocion_politicas_inmutables BEFORE UPDATE OR DELETE ON promocion_politicas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE promociones (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('descuento', 'combo')),
    descuento_pct NUMERIC(5,2) NOT NULL CHECK (descuento_pct > 0 AND descuento_pct < 100),
    precio_base_clp INTEGER NOT NULL CHECK (precio_base_clp > 0),
    precio_promo_clp INTEGER NOT NULL CHECK (precio_promo_clp > 0),
    costo_unitario_clp NUMERIC(18,2) NOT NULL CHECK (costo_unitario_clp >= 0),
    margen_pct NUMERIC(7,2) NOT NULL,
    margen_minimo_pct NUMERIC(5,2) NOT NULL,
    dias_a_vencer INTEGER NOT NULL CHECK (dias_a_vencer >= 0),
    stock_unidades INTEGER NOT NULL CHECK (stock_unidades >= 0),
    unidades_sugeridas INTEGER NOT NULL CHECK (unidades_sugeridas >= 0),
    merma_evitable_unidades INTEGER NOT NULL CHECK (merma_evitable_unidades >= 0),
    merma_evitable_clp BIGINT NOT NULL,
    costo_incremental_clp BIGINT NOT NULL,
    canibalizacion_clp BIGINT NOT NULL,
    contribucion_delta_clp BIGINT NOT NULL,
    supuestos JSONB NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('propuesta', 'bloqueada', 'aprobada', 'rechazada', 'activa', 'cerrada')),
    motivo_bloqueo TEXT,
    propuesto_por TEXT NOT NULL,
    decidido_por TEXT,
    decidido_en TIMESTAMPTZ,
    motivo_decision TEXT,
    clave TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);
CREATE UNIQUE INDEX promociones_clave_uq ON promociones (empresa_id, clave) WHERE clave IS NOT NULL;
CREATE INDEX promociones_estado ON promociones (empresa_id, sucursal_id, estado, creado_en DESC);

CREATE TABLE promocion_items (
    empresa_id TEXT NOT NULL,
    promocion_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    cantidad INTEGER NOT NULL CHECK (cantidad > 0),
    precio_clp INTEGER NOT NULL CHECK (precio_clp > 0),
    PRIMARY KEY (empresa_id, promocion_id, producto_id),
    FOREIGN KEY (empresa_id, promocion_id) REFERENCES promociones(empresa_id, id),
    FOREIGN KEY (empresa_id, producto_id, version) REFERENCES producto_versiones(empresa_id, producto_id, version)
);
CREATE TRIGGER promocion_items_inmutables BEFORE UPDATE OR DELETE ON promocion_items
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE promocion_lotes (
    empresa_id TEXT NOT NULL,
    promocion_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    lote_id TEXT NOT NULL,
    fecha_limite DATE NOT NULL,
    saldo NUMERIC(18,6) NOT NULL,
    costo_unitario_clp NUMERIC(18,6),
    PRIMARY KEY (empresa_id, promocion_id, insumo_id, lote_id),
    FOREIGN KEY (empresa_id, promocion_id) REFERENCES promociones(empresa_id, id),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES lotes(empresa_id, id)
);
CREATE TRIGGER promocion_lotes_inmutables BEFORE UPDATE OR DELETE ON promocion_lotes
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE promocion_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    promocion_id TEXT NOT NULL,
    evento TEXT NOT NULL CHECK (evento IN ('propuesta', 'bloqueada', 'aprobada', 'rechazada', 'activada', 'cerrada')),
    actor TEXT NOT NULL,
    motivo TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, promocion_id) REFERENCES promociones(empresa_id, id)
);
CREATE INDEX promocion_eventos_promo ON promocion_eventos (empresa_id, promocion_id, id);
CREATE TRIGGER promocion_eventos_inmutables BEFORE UPDATE OR DELETE ON promocion_eventos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
