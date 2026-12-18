-- RF-073 / SDD-10 (CA-10.01): ciclo de vida del catálogo y discontinuación (archivo lógico sin borrado).
-- Nota: D-04 (bloqueo de pedidos por falta de insumos) fue retirado y NO se implementa aquí.
-- Este esquema cubre SDD-10: detectar productos/insumos inactivos en ventana configurable (propuesta inicial 90 días,
-- no política aprobada), evaluar dependencias (última compra, última venta, stock, recetas vigentes, órdenes abiertas),
-- proponer y aprobar archivo lógico diferenciando SKU temporal y discontinuado, conservar histórico y reactivar con permiso.

ALTER TABLE productos_venta
    ADD COLUMN activo BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN clasificacion TEXT NOT NULL DEFAULT 'vigente'
        CHECK (clasificacion IN ('vigente', 'temporal', 'discontinuado'));

ALTER TABLE insumos
    ADD COLUMN clasificacion TEXT NOT NULL DEFAULT 'vigente'
        CHECK (clasificacion IN ('vigente', 'temporal', 'discontinuado'));

CREATE TABLE catalogo_ciclo_vida_propuestas (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    tipo_item TEXT NOT NULL CHECK (tipo_item IN ('producto', 'insumo')),
    item_id TEXT NOT NULL,
    clasificacion_propuesta TEXT NOT NULL CHECK (clasificacion_propuesta IN ('temporal', 'discontinuado')),
    ventana_dias INTEGER NOT NULL CHECK (ventana_dias BETWEEN 1 AND 3650),
    alcance_bloqueo TEXT NOT NULL CHECK (alcance_bloqueo IN ('ventas', 'compras', 'ambos')),
    ultima_venta_en TIMESTAMPTZ,
    ultima_compra_en DATE,
    stock_actual NUMERIC(18,6),
    recetas_activas JSONB NOT NULL DEFAULT '[]',
    ordenes_abiertas JSONB NOT NULL DEFAULT '[]',
    estado TEXT NOT NULL CHECK (estado IN ('propuesta', 'archivado', 'rechazada', 'reactivado')),
    justificacion TEXT NOT NULL,
    propuesto_por TEXT NOT NULL,
    decidido_por TEXT,
    decidido_en TIMESTAMPTZ,
    motivo_decision TEXT,
    clave TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id)
);
CREATE UNIQUE INDEX catalogo_cv_propuestas_clave_uq ON catalogo_ciclo_vida_propuestas (empresa_id, clave) WHERE clave IS NOT NULL;
CREATE INDEX catalogo_cv_propuestas_item ON catalogo_ciclo_vida_propuestas (empresa_id, tipo_item, item_id, creado_en DESC);

CREATE TABLE catalogo_ciclo_vida_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    propuesta_id TEXT,
    tipo_item TEXT NOT NULL CHECK (tipo_item IN ('producto', 'insumo')),
    item_id TEXT NOT NULL,
    evento TEXT NOT NULL CHECK (evento IN ('propuesta', 'archivado', 'rechazada', 'reactivado')),
    clasificacion TEXT NOT NULL CHECK (clasificacion IN ('vigente', 'temporal', 'discontinuado')),
    actor TEXT NOT NULL,
    motivo TEXT NOT NULL,
    datos JSONB NOT NULL DEFAULT '{}',
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, propuesta_id) REFERENCES catalogo_ciclo_vida_propuestas(empresa_id, id)
);
CREATE INDEX catalogo_cv_eventos_item ON catalogo_ciclo_vida_eventos (empresa_id, tipo_item, item_id, id DESC);
CREATE TRIGGER catalogo_cv_eventos_inmutables BEFORE UPDATE OR DELETE ON catalogo_ciclo_vida_eventos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
