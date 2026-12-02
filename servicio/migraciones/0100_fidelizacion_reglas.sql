-- Programa de fidelización: definición de reglas versionada (ver servicio/fidelizacion.py).
-- Un borrador editable y una versión publicada por empresa; las publicadas y archivadas son inmutables.
-- Reversión: DROP TRIGGER fidelizacion_reglas_inmutable ON fidelizacion_reglas;
--            DROP FUNCTION fidelizacion_reglas_inmutable(); DROP TABLE fidelizacion_reglas;
CREATE TABLE fidelizacion_reglas (
    id TEXT PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    estado TEXT NOT NULL CHECK (estado IN ('borrador', 'publicada', 'archivada')),
    reglas JSONB NOT NULL,
    huella TEXT NOT NULL,
    nota TEXT CHECK (nota IS NULL OR length(nota) <= 300),
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actualizado_por TEXT,
    actualizado_en TIMESTAMPTZ,
    publicado_por TEXT,
    publicado_en TIMESTAMPTZ,
    UNIQUE (empresa_id, version)
);
CREATE UNIQUE INDEX fidelizacion_una_publicada ON fidelizacion_reglas (empresa_id) WHERE estado = 'publicada';
CREATE UNIQUE INDEX fidelizacion_un_borrador ON fidelizacion_reglas (empresa_id) WHERE estado = 'borrador';

CREATE FUNCTION fidelizacion_reglas_inmutable() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.estado <> 'borrador' THEN
            RAISE EXCEPTION 'una versión %.% de reglas no se borra', OLD.empresa_id, OLD.version;
        END IF;
        RETURN OLD;
    END IF;
    -- Solo el borrador cambia sus reglas; publicada y archivada conservan definición, huella y versión.
    IF OLD.estado <> 'borrador' AND (NEW.reglas IS DISTINCT FROM OLD.reglas OR NEW.huella <> OLD.huella
                                     OR NEW.version <> OLD.version OR NEW.empresa_id <> OLD.empresa_id) THEN
        RAISE EXCEPTION 'la versión % de reglas ya está publicada y no se modifica', OLD.version;
    END IF;
    IF OLD.estado = 'archivada' AND NEW.estado <> 'archivada' THEN
        RAISE EXCEPTION 'una versión archivada no se reactiva; publique un borrador nuevo';
    END IF;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER fidelizacion_reglas_inmutable
    BEFORE UPDATE OR DELETE ON fidelizacion_reglas
    FOR EACH ROW EXECUTE FUNCTION fidelizacion_reglas_inmutable();
