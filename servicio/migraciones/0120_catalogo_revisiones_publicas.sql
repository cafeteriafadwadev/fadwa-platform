-- RF-010 (CP-01.03, ADR-0019 fase 2): revisión publicada del catálogo.
-- publicar_producto sigue siendo operativo (POS). Lo que ve el público es solo una revisión
-- numerada e inmutable que Gerencia/Administración publican a propósito. Una venta cerrada
-- conserva su versión; un cambio de precio no sale a la web hasta publicar una revisión nueva.

CREATE TABLE catalogo_revisiones (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    publicada_por TEXT NOT NULL,
    publicada_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    motivo TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (empresa_id, sucursal_id, revision),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);

CREATE TABLE catalogo_revision_items (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    producto_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    PRIMARY KEY (empresa_id, sucursal_id, revision, producto_id),
    FOREIGN KEY (empresa_id, sucursal_id, revision) REFERENCES catalogo_revisiones(empresa_id, sucursal_id, revision),
    FOREIGN KEY (empresa_id, producto_id, version) REFERENCES producto_versiones(empresa_id, producto_id, version)
);

CREATE TRIGGER catalogo_revisiones_inmutables BEFORE UPDATE OR DELETE ON catalogo_revisiones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
CREATE TRIGGER catalogo_revision_items_inmutables BEFORE UPDATE OR DELETE ON catalogo_revision_items
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
