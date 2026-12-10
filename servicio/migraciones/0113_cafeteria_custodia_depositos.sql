-- Incremento 3 · retiros, custodia y depósitos del efectivo (RF-040, RF-078 / D-12, SDD-11).
--
-- D-12 (ajustado por Gerencia el 2026-12-10): el retiro de caja crea la tarea en el perfil del
-- encargado de compras (Enrique) y un aviso DENTRO de la aplicación, no por WhatsApp. El aviso
-- queda en `notificaciones`, dirigido a un rol (y a la sucursal, si aplica); cada usuario que lo lee
-- deja su marca en `notificacion_lecturas`. No se llama a ningún servicio externo.
-- Custodia: Enrique confirma lo que recibió (diferencia justificada) y luego registra el depósito
-- bancario con su comprobante, aplicado a uno o más retiros recibidos. Todo es de solo inserción.
-- Reversión: servicio/migraciones/reversiones/0113_cafeteria_custodia_depositos.sql.
CREATE TABLE notificaciones (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    canal TEXT NOT NULL CHECK (canal IN ('app')),
    destinatario_rol TEXT NOT NULL,
    sucursal_id TEXT,
    referencia TEXT NOT NULL,
    titulo TEXT NOT NULL,
    texto TEXT NOT NULL,
    enlace TEXT NOT NULL CHECK (left(enlace, 1) = '/'),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, canal, referencia)
);
CREATE INDEX notificaciones_por_rol ON notificaciones (empresa_id, destinatario_rol, creado_en DESC);
CREATE TRIGGER notificaciones_inmutables BEFORE UPDATE OR DELETE ON notificaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE notificacion_lecturas (
    empresa_id TEXT NOT NULL,
    notificacion_id TEXT NOT NULL,
    usuario_id TEXT NOT NULL,
    leido_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, notificacion_id, usuario_id),
    FOREIGN KEY (empresa_id, notificacion_id) REFERENCES notificaciones(empresa_id, id)
);
CREATE TRIGGER notificacion_lecturas_inmutables BEFORE UPDATE OR DELETE ON notificacion_lecturas
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

-- Notificaciones en el teléfono (Web Push, estándar de los navegadores; sin proveedor contratado):
-- cada teléfono o navegador que el usuario activa deja su suscripción. Es configuración, no registro
-- contable: se borra cuando el usuario la desactiva o el servicio de push la da por vencida (404/410).
CREATE TABLE push_suscripciones (
    empresa_id TEXT NOT NULL,
    usuario_id TEXT NOT NULL,
    endpoint TEXT NOT NULL CHECK (left(endpoint, 8) = 'https://' AND length(endpoint) <= 1000),
    p256dh TEXT NOT NULL CHECK (length(p256dh) BETWEEN 80 AND 100),
    auth TEXT NOT NULL CHECK (length(auth) BETWEEN 16 AND 32),
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (endpoint)
);
CREATE INDEX push_suscripciones_usuario ON push_suscripciones (empresa_id, usuario_id);

-- Cada aviso se procesa para push una sola vez (solo inserción): cuántos teléfonos lo recibieron.
CREATE TABLE notificacion_push (
    empresa_id TEXT NOT NULL,
    notificacion_id TEXT NOT NULL,
    enviados INTEGER NOT NULL CHECK (enviados >= 0),
    fallidos INTEGER NOT NULL CHECK (fallidos >= 0),
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, notificacion_id),
    FOREIGN KEY (empresa_id, notificacion_id) REFERENCES notificaciones(empresa_id, id)
);
CREATE TRIGGER notificacion_push_inmutable BEFORE UPDATE OR DELETE ON notificacion_push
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
