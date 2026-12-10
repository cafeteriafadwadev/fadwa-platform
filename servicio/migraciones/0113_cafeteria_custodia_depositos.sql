-- Incremento 3 · retiros, custodia y depósitos del efectivo (RF-040, RF-078 / D-12, SDD-11).
--
-- D-12: el retiro de caja (un clic) crea la tarea en el perfil del encargado de compras (Enrique)
-- y el aviso por WhatsApp antes de que vaya por el efectivo. La tarea es el retiro sin recepción;
-- el aviso queda en `notificaciones` con estado 'simulado' mientras no exista un contrato con un
-- proveedor de WhatsApp (simulación no es integración).
-- Custodia: Enrique confirma lo que recibió (diferencia justificada) y luego registra el depósito
-- bancario con su comprobante, aplicado a uno o más retiros recibidos. Todo es de solo inserción.
-- Reversión: servicio/migraciones/reversiones/0113_cafeteria_custodia_depositos.sql.
CREATE TABLE notificaciones (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    canal TEXT NOT NULL CHECK (canal IN ('whatsapp')),
    destinatario_rol TEXT NOT NULL,
    sucursal_id TEXT,
    referencia TEXT NOT NULL,
    texto TEXT NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('simulado', 'enviado', 'fallido')),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, canal, referencia)
);
CREATE TRIGGER notificaciones_inmutables BEFORE UPDATE OR DELETE ON notificaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE custodia_recepciones (
    empresa_id TEXT NOT NULL,
    movimiento_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    recibido_por TEXT NOT NULL,
    monto_retirado_clp INTEGER NOT NULL CHECK (monto_retirado_clp > 0),
    monto_recibido_clp INTEGER NOT NULL CHECK (monto_recibido_clp >= 0),
    nota TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, movimiento_id),
    FOREIGN KEY (empresa_id, movimiento_id) REFERENCES caja_movimientos(empresa_id, id),
    CHECK (monto_recibido_clp = monto_retirado_clp OR length(btrim(coalesce(nota, ''))) >= 10)
);
CREATE TRIGGER custodia_recepciones_inmutables BEFORE UPDATE OR DELETE ON custodia_recepciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE custodia_depositos (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    fecha DATE NOT NULL,
    banco TEXT NOT NULL CHECK (length(btrim(banco)) > 0),
    comprobante TEXT NOT NULL CHECK (length(btrim(comprobante)) > 0),
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    registrado_por TEXT NOT NULL,
    nota TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, banco, comprobante)
);
CREATE TRIGGER custodia_depositos_inmutables BEFORE UPDATE OR DELETE ON custodia_depositos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE custodia_aplicaciones (
    empresa_id TEXT NOT NULL,
    deposito_id TEXT NOT NULL,
    movimiento_id TEXT NOT NULL,
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    PRIMARY KEY (empresa_id, deposito_id, movimiento_id),
    FOREIGN KEY (empresa_id, deposito_id) REFERENCES custodia_depositos(empresa_id, id),
    FOREIGN KEY (empresa_id, movimiento_id) REFERENCES custodia_recepciones(empresa_id, movimiento_id)
);
CREATE INDEX custodia_aplicaciones_retiro ON custodia_aplicaciones (empresa_id, movimiento_id);
CREATE TRIGGER custodia_aplicaciones_inmutables BEFORE UPDATE OR DELETE ON custodia_aplicaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
