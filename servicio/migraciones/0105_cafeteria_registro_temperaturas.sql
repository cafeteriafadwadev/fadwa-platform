-- Registro sanitario de temperaturas (Reglamento Sanitario de los Alimentos, fiscalización SEREMI/MINSAL).
-- Cada lectura ya es de solo inserción (trigger temperaturas_inmutables). Una corrección es una
-- lectura nueva que apunta a la original, con motivo; la original sigue visible.
ALTER TABLE registros_temperatura
    ADD COLUMN corrige_a TEXT,
    ADD COLUMN motivo_correccion TEXT;

ALTER TABLE registros_temperatura
    ADD CONSTRAINT temperatura_corrige_existente
        FOREIGN KEY (empresa_id, corrige_a) REFERENCES registros_temperatura(empresa_id, id),
    ADD CONSTRAINT temperatura_correccion_con_motivo
        CHECK (corrige_a IS NULL OR length(btrim(coalesce(motivo_correccion, ''))) > 0);

-- Una lectura se corrige una sola vez; para volver a corregir se corrige la corrección (cadena trazable).
CREATE UNIQUE INDEX temperatura_una_correccion ON registros_temperatura (empresa_id, corrige_a) WHERE corrige_a IS NOT NULL;
CREATE INDEX temperaturas_por_periodo ON registros_temperatura (empresa_id, sucursal_id, creado_en);
