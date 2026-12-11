-- Lista de compras semanal (RF-030, ADR-0014): foto de lo agotado y lo bajo su mínimo, una por local y semana.
-- `semana` es el lunes. Reversión: servicio/migraciones/reversiones/0116_cafeteria_lista_semanal.sql.
CREATE TABLE listas_compra_semanales (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    semana DATE NOT NULL CHECK (extract(isodow FROM semana) = 1),
    contenido JSONB NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, sucursal_id, semana),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);
CREATE TRIGGER listas_compra_semanales_inmutables BEFORE UPDATE OR DELETE ON listas_compra_semanales
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
