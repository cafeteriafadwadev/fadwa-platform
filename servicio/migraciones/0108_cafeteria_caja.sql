-- Cafetería · caja y custodia (Incremento 3, RF-040, SDD-02, CP-02.03).
-- Adaptado de la caja del hotel (Herencia 0050_caja_y_contabilidad): turnos con fondo inicial, arqueo por
-- denominación, cuadratura por medio, entrega de efectivo al turno siguiente y movimientos de solo inserción.
-- Diferencias con Herencia: todo va por empresa y sucursal (FK compuestas), no se alteran los pagos
-- (el vínculo con el turno vive en el movimiento de caja) y los retiros registran custodio emisor y receptor.
-- Importes en CLP enteros; los movimientos llevan signo (entra +, sale -).
-- Reversión: servicio/migraciones/reversiones/0108_cafeteria_caja.sql (probada en test_caja.py).

CREATE TABLE caja_turnos (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    caja TEXT NOT NULL DEFAULT 'principal' CHECK (length(trim(caja)) > 0),
    estado TEXT NOT NULL DEFAULT 'abierto' CHECK (estado IN ('abierto', 'cerrado')),
    fecha_negocio DATE NOT NULL,
    abierto_por TEXT NOT NULL,
    abierto_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    fondo_inicial_clp INTEGER NOT NULL CHECK (fondo_inicial_clp >= 0),
    recibido_de_turno_id TEXT,
    diferencia_recepcion_clp INTEGER,
    nota_apertura TEXT,
    cerrado_por TEXT,
    cerrado_en TIMESTAMPTZ,
    efectivo_esperado_clp INTEGER,
    efectivo_contado_clp INTEGER,
    diferencia_clp INTEGER,
    justificacion TEXT,
    arqueo JSONB,
    cuadratura JSONB,
    requiere_revision BOOLEAN NOT NULL DEFAULT false,
    entrega_siguiente_clp INTEGER CHECK (entrega_siguiente_clp IS NULL OR entrega_siguiente_clp >= 0),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, recibido_de_turno_id) REFERENCES caja_turnos(empresa_id, id),
    CHECK (estado = 'abierto' OR (cerrado_en IS NOT NULL AND efectivo_contado_clp IS NOT NULL))
);
-- Una sola apertura vigente por caja física de cada sucursal.
CREATE UNIQUE INDEX caja_turnos_uno_abierto ON caja_turnos (empresa_id, sucursal_id, caja) WHERE estado = 'abierto';
-- El efectivo de un turno cerrado lo recibe un solo turno siguiente.
CREATE UNIQUE INDEX caja_turnos_recepcion_unica ON caja_turnos (empresa_id, recibido_de_turno_id)
    WHERE recibido_de_turno_id IS NOT NULL;
CREATE INDEX caja_turnos_fecha ON caja_turnos (empresa_id, sucursal_id, fecha_negocio);

-- Un turno cerrado no cambia más; un turno no se borra.
CREATE FUNCTION caja_turno_cerrado_inmutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'los turnos de caja no se borran' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF OLD.estado = 'cerrado' THEN
        RAISE EXCEPTION 'turno de caja cerrado: no admite cambios' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER caja_turnos_inmutable BEFORE UPDATE OR DELETE ON caja_turnos
    FOR EACH ROW EXECUTE FUNCTION caja_turno_cerrado_inmutable();

-- Movimientos de caja: cobros y reversas que vienen de los pagos, ingresos, egresos y retiros de efectivo.
-- turno_id NULL = cobro con la caja cerrada: lo absorbe el turno que se abre después (igual que Herencia).
CREATE TABLE caja_movimientos (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    caja TEXT NOT NULL DEFAULT 'principal',
    turno_id TEXT,
    tipo TEXT NOT NULL CHECK (tipo IN ('cobro', 'reversa_cobro', 'ingreso', 'egreso', 'retiro')),
    medio TEXT NOT NULL CHECK (medio IN ('efectivo', 'tarjeta', 'transferencia')),
    monto_clp INTEGER NOT NULL CHECK (monto_clp <> 0),
    pago_id TEXT,
    reversa_id TEXT,
    motivo TEXT,
    respaldo TEXT,
    custodio_emisor TEXT,
    custodio_receptor TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, turno_id) REFERENCES caja_turnos(empresa_id, sucursal_id, id),
    FOREIGN KEY (empresa_id, pago_id) REFERENCES pagos(empresa_id, id),
    FOREIGN KEY (empresa_id, reversa_id) REFERENCES reversas_pago(empresa_id, id),
    -- Signo y vínculos coherentes con el tipo.
    CHECK ((tipo IN ('cobro', 'ingreso') AND monto_clp > 0) OR (tipo IN ('reversa_cobro', 'egreso', 'retiro') AND monto_clp < 0)),
    CHECK (tipo <> 'cobro' OR pago_id IS NOT NULL),
    CHECK (tipo <> 'reversa_cobro' OR (pago_id IS NOT NULL AND reversa_id IS NOT NULL)),
    CHECK (tipo NOT IN ('ingreso', 'egreso', 'retiro') OR (turno_id IS NOT NULL AND length(trim(coalesce(motivo, ''))) > 0)),
    CHECK (tipo <> 'retiro' OR (medio = 'efectivo' AND length(trim(coalesce(custodio_receptor, ''))) > 0))
);
-- Un pago entra a la caja una sola vez, y su reversa también (RF-004, RF-021).
CREATE UNIQUE INDEX caja_un_cobro_por_pago ON caja_movimientos (empresa_id, pago_id) WHERE tipo = 'cobro';
CREATE UNIQUE INDEX caja_una_reversa_por_pago ON caja_movimientos (empresa_id, reversa_id) WHERE tipo = 'reversa_cobro';
CREATE INDEX caja_movimientos_turno ON caja_movimientos (empresa_id, turno_id);
CREATE INDEX caja_movimientos_sin_turno ON caja_movimientos (empresa_id, sucursal_id, caja, creado_en) WHERE turno_id IS NULL;

CREATE TRIGGER caja_movimientos_inmutables BEFORE UPDATE OR DELETE ON caja_movimientos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Un turno cerrado no recibe movimientos nuevos (defensa en la base además del bloqueo en el servicio).
CREATE FUNCTION caja_movimiento_turno_abierto() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.turno_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM caja_turnos t WHERE t.empresa_id = NEW.empresa_id AND t.id = NEW.turno_id AND t.estado <> 'abierto'
    ) THEN
        RAISE EXCEPTION 'turno de caja cerrado: no admite movimientos' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER caja_movimientos_turno_abierto BEFORE INSERT ON caja_movimientos
    FOR EACH ROW EXECUTE FUNCTION caja_movimiento_turno_abierto();

-- Diferencia de cuadratura (CLP, por medio) desde la cual un cierre queda para revisión de Administración.
-- 0 = toda diferencia se revisa. Se cambia en ajustes_plataforma, no en el código.
INSERT INTO ajustes_plataforma (clave, valor, actualizado_por)
VALUES ('caja_tolerancia_revision_clp', 0, 'migracion_0108')
ON CONFLICT (clave) DO NOTHING;
