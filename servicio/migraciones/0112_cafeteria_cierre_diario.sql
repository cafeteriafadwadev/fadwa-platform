-- Incremento 3 · cierre diario de caja con reapertura autorizada (RF-040, SDD-02, CP-02.03).
--
-- Cada cierre y cada reapertura de un día de una sucursal es una fila nueva (solo inserción): el
-- historial completo queda a la vista y nada se sobrescribe. El estado del día es la última fila:
-- 'cierre' = cerrado, 'reapertura' = abierto otra vez. El cierre guarda la foto de los totales del día
-- (resumen) tal como estaban al cerrarlo; un cierre posterior deja su propia foto.
-- Con el día cerrado no se abre otro turno con esa fecha (defensa en la base además del servicio).
-- Reversión: servicio/migraciones/reversiones/0112_cafeteria_cierre_diario.sql.
CREATE TABLE caja_dias (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    fecha DATE NOT NULL,
    version INTEGER NOT NULL CHECK (version > 0),
    tipo TEXT NOT NULL CHECK (tipo IN ('cierre', 'reapertura')),
    actor TEXT NOT NULL,
    motivo TEXT,
    resumen JSONB,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, sucursal_id, fecha, version),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    -- Las versiones alternan: impares cierran, pares reabren.
    CHECK ((tipo = 'cierre') = (version % 2 = 1)),
    CHECK (tipo <> 'cierre' OR resumen IS NOT NULL),
    CHECK (tipo <> 'reapertura' OR length(btrim(coalesce(motivo, ''))) >= 10)
);
CREATE TRIGGER caja_dias_inmutables BEFORE UPDATE OR DELETE ON caja_dias
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE FUNCTION caja_turno_dia_abierto() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (SELECT d.tipo FROM caja_dias d WHERE d.empresa_id = NEW.empresa_id AND d.sucursal_id = NEW.sucursal_id
        AND d.fecha = NEW.fecha_negocio ORDER BY d.version DESC LIMIT 1) = 'cierre' THEN
        RAISE EXCEPTION 'el día % ya está cerrado en esta sucursal', NEW.fecha_negocio USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER caja_turnos_dia_abierto BEFORE INSERT ON caja_turnos
    FOR EACH ROW EXECUTE FUNCTION caja_turno_dia_abierto();
