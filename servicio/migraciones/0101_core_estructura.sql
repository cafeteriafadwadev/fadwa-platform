-- Núcleo común de la plataforma (RF-001, RF-002, RF-004, RF-060, RF-061): empresas, unidades de negocio,
-- sucursales, membresías por ámbito, bandeja de salida y auditoría de solo inserción.
-- Lo usan todas las verticales; no contiene reglas de cafetería ni de hotel.

CREATE TABLE empresas (
    id TEXT PRIMARY KEY,
    rut TEXT NOT NULL UNIQUE,
    razon_social TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Servicios compartidos habilitables por sociedad (RF-001): una sociedad sin POS puede comprar.
CREATE TABLE empresa_servicios (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    servicio TEXT NOT NULL CHECK (servicio IN ('compras', 'contabilidad', 'financiamiento')),
    PRIMARY KEY (empresa_id, servicio)
);

CREATE TABLE unidades_negocio (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    PRIMARY KEY (empresa_id, id)
);

CREATE TABLE sucursales (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    unidad_id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    zona_horaria TEXT NOT NULL DEFAULT 'America/Santiago',
    pos_habilitado BOOLEAN NOT NULL DEFAULT false,
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, unidad_id) REFERENCES unidades_negocio(empresa_id, id)
);

-- Membresía: usuario, rol y ámbito. sucursal_id NULL = toda la empresa.
CREATE TABLE membresias (
    id BIGSERIAL PRIMARY KEY,
    usuario_id TEXT NOT NULL REFERENCES usuarios(id),
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    sucursal_id TEXT,
    rol TEXT NOT NULL CHECK (rol IN ('caja', 'produccion', 'bodega', 'administracion', 'finanzas', 'gerencia', 'auditoria')),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);
CREATE UNIQUE INDEX membresias_unicas ON membresias (usuario_id, empresa_id, COALESCE(sucursal_id, '*'), rol);

-- Bandeja de salida (RF-004): se escribe en la misma transacción que el cambio de origen.
CREATE TABLE outbox_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    tipo TEXT NOT NULL,
    agregado_id TEXT NOT NULL,
    correlacion TEXT NOT NULL,
    carga JSONB NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'publicado', 'en_revision')),
    intentos INTEGER NOT NULL DEFAULT 0,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    publicado_en TIMESTAMPTZ,
    UNIQUE (empresa_id, tipo, agregado_id)
);

-- Deduplicación de consumidores por evento.
CREATE TABLE outbox_consumos (
    consumidor TEXT NOT NULL,
    evento_id BIGINT NOT NULL REFERENCES outbox_eventos(id),
    procesado_en TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (consumidor, evento_id)
);

-- Auditoría de operaciones (RF-061): solo inserción.
CREATE TABLE auditoria_operaciones (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT,
    actor TEXT NOT NULL,
    accion TEXT NOT NULL,
    entidad TEXT NOT NULL,
    entidad_id TEXT NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    datos JSONB NOT NULL DEFAULT '{}'::jsonb,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp()
);

CREATE FUNCTION nucleo_solo_insercion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'la tabla % es de solo inserción', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END;
$$;

CREATE TRIGGER auditoria_inmutable BEFORE UPDATE OR DELETE ON auditoria_operaciones
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
