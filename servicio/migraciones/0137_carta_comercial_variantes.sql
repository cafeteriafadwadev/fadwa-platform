-- Carta comercial pública (categorías de menú, presentación y variantes).
-- Separa la categoría comercial (salado, sandwiches, …) de la estación de preparación
-- (barra/cocina/vitrina en producto_versiones), que cocina/KDS siguen usando intacta.

CREATE TABLE carta_categorias (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    title TEXT NOT NULL,
    subtitle TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    extra TEXT NOT NULL DEFAULT '',
    position INTEGER NOT NULL DEFAULT 0,
    menu TEXT NOT NULL DEFAULT 'carta',
    PRIMARY KEY (empresa_id, id)
);

ALTER TABLE productos_venta
    ADD COLUMN descripcion TEXT NOT NULL DEFAULT '',
    ADD COLUMN nota TEXT NOT NULL DEFAULT '',
    ADD COLUMN orden INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN categoria_comercial_id TEXT,
    ADD COLUMN externo_id TEXT,
    ADD CONSTRAINT productos_venta_categoria_comercial_fk
        FOREIGN KEY (empresa_id, categoria_comercial_id)
        REFERENCES carta_categorias(empresa_id, id);

CREATE UNIQUE INDEX productos_venta_externo_id_uq
    ON productos_venta (empresa_id, externo_id)
    WHERE externo_id IS NOT NULL;

CREATE TABLE producto_variantes (
    empresa_id TEXT NOT NULL,
    producto_id TEXT NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL,
    precio_clp INTEGER NOT NULL CHECK (precio_clp > 0),
    orden INTEGER NOT NULL DEFAULT 0,
    activo BOOLEAN NOT NULL DEFAULT true,
    PRIMARY KEY (empresa_id, producto_id, id),
    FOREIGN KEY (empresa_id, producto_id) REFERENCES productos_venta(empresa_id, id)
);

-- Congela las variantes junto a la revisión pública (RF-010): el público no ve cambios
-- operativos de variantes hasta una nueva publicación.
CREATE TABLE catalogo_revision_variantes (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    producto_id TEXT NOT NULL,
    variante_id TEXT NOT NULL,
    name TEXT NOT NULL,
    precio_clp INTEGER NOT NULL CHECK (precio_clp > 0),
    orden INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (empresa_id, sucursal_id, revision, producto_id, variante_id),
    FOREIGN KEY (empresa_id, sucursal_id, revision, producto_id)
        REFERENCES catalogo_revision_items(empresa_id, sucursal_id, revision, producto_id)
);

CREATE TRIGGER catalogo_revision_variantes_inmutables
    BEFORE UPDATE OR DELETE ON catalogo_revision_variantes
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

ALTER TABLE lineas_cuenta
    ADD COLUMN variante_id TEXT;
