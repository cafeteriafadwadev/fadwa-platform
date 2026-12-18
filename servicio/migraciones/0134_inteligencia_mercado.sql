-- RF-076, RF-077, RF-078, RF-079, RF-080, RF-085 / SDD-14 (CA-14.01..05, CA-14.10):
-- Inteligencia de mercado y gobernanza de fuentes e IA sobre PostgreSQL.
-- Reglas clave en la base:
-- * Solo objetivos comerciales (no perfiles personales ni seguimiento de clientes individuales).
-- * Segregación de funciones: quien registra una fuente NO puede aprobarla.
-- * Deduplicación por (empresa_id, fuente_id, contenido_sha256).
-- * Eventos de gobernanza de fuentes de solo inserción.
-- * Ninguna señal, tendencia o propuesta de evento modifica precios, carta ni crea reservas automáticamente.

CREATE TABLE mi_competidores (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    nombre TEXT NOT NULL,
    categoria TEXT NOT NULL,
    zona TEXT NOT NULL,
    url_publica TEXT,
    cuenta_profesional TEXT,
    es_objetivo_comercial BOOLEAN NOT NULL CHECK (es_objetivo_comercial = true),
    activo BOOLEAN NOT NULL DEFAULT true,
    registrado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id)
);
CREATE UNIQUE INDEX mi_competidores_unico ON mi_competidores (empresa_id, lower(nombre), lower(zona));

CREATE TABLE mi_fuentes (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    competidor_id TEXT NOT NULL,
    url TEXT NOT NULL,
    metodo TEXT NOT NULL CHECK (metodo IN ('api_oficial', 'manual', 'osintgram_experimental')),
    responsable TEXT NOT NULL,
    licencia TEXT NOT NULL,
    uso_comercial BOOLEAN NOT NULL,
    retencion_dias INTEGER NOT NULL CHECK (retencion_dias BETWEEN 1 AND 3650),
    cuota_diaria_items INTEGER NOT NULL CHECK (cuota_diaria_items >= 1),
    presupuesto_mensual_clp INTEGER NOT NULL CHECK (presupuesto_mensual_clp >= 0),
    campos_permitidos JSONB NOT NULL DEFAULT '[]',
    vigencia_hasta DATE NOT NULL,
    estado TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado IN ('pendiente', 'aprobada', 'suspendida', 'revocada')),
    registrado_por TEXT NOT NULL,
    aprobado_por TEXT,
    motivo_estado TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, url),
    FOREIGN KEY (empresa_id, competidor_id) REFERENCES mi_competidores(empresa_id, id),
    CHECK (aprobado_por IS NULL OR aprobado_por <> registrado_por)
);
CREATE INDEX mi_fuentes_estado ON mi_fuentes (empresa_id, estado, vigencia_hasta);

CREATE TABLE mi_fuente_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    fuente_id TEXT NOT NULL,
    evento TEXT NOT NULL CHECK (evento IN ('registrada', 'aprobada', 'suspendida', 'revocada')),
    actor TEXT NOT NULL,
    motivo TEXT NOT NULL DEFAULT '',
    datos JSONB NOT NULL DEFAULT '{}',
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, fuente_id) REFERENCES mi_fuentes(empresa_id, id)
);
CREATE INDEX mi_fuente_eventos_fuente ON mi_fuente_eventos (empresa_id, fuente_id, id DESC);
CREATE TRIGGER mi_fuente_eventos_inmutables BEFORE UPDATE OR DELETE ON mi_fuente_eventos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE mi_recolecciones (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    fuente_id TEXT NOT NULL,
    adaptador TEXT NOT NULL CHECK (adaptador IN ('api_oficial', 'manual', 'osintgram_experimental')),
    estado TEXT NOT NULL CHECK (estado IN ('programada', 'ejecutada', 'diferida', 'suspendida', 'cancelada', 'fallida')),
    cursor_entrada TEXT,
    cursor_salida TEXT,
    http_status INTEGER,
    proximo_intento_en TIMESTAMPTZ,
    items_nuevos INTEGER NOT NULL DEFAULT 0 CHECK (items_nuevos >= 0),
    items_duplicados INTEGER NOT NULL DEFAULT 0 CHECK (items_duplicados >= 0),
    costo_clp INTEGER NOT NULL DEFAULT 0 CHECK (costo_clp >= 0),
    error_detalle TEXT,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, fuente_id) REFERENCES mi_fuentes(empresa_id, id)
);
CREATE INDEX mi_recolecciones_fuente ON mi_recolecciones (empresa_id, fuente_id, creado_en DESC);

CREATE TABLE mi_observaciones (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    fuente_id TEXT NOT NULL,
    recoleccion_id TEXT NOT NULL,
    referencia_externa TEXT NOT NULL DEFAULT '',
    contenido_sha256 TEXT NOT NULL,
    texto_minimo TEXT,
    enlace TEXT,
    fecha_publicacion TIMESTAMPTZ NOT NULL,
    interacciones_proxy INTEGER CHECK (interacciones_proxy IS NULL OR interacciones_proxy >= 0),
    sospechoso_inyeccion BOOLEAN NOT NULL DEFAULT false,
    purgado_por_revocacion BOOLEAN NOT NULL DEFAULT false,
    capturado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, fuente_id, contenido_sha256),
    FOREIGN KEY (empresa_id, fuente_id) REFERENCES mi_fuentes(empresa_id, id),
    FOREIGN KEY (empresa_id, recoleccion_id) REFERENCES mi_recolecciones(empresa_id, id)
);
CREATE INDEX mi_observaciones_fuente ON mi_observaciones (empresa_id, fuente_id, capturado_en DESC);

CREATE TABLE mi_senales (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    observacion_id TEXT NOT NULL,
    competidor_id TEXT NOT NULL,
    fuente_id TEXT NOT NULL,
    categoria TEXT NOT NULL,
    producto_nombre TEXT NOT NULL,
    variante_tamano TEXT,
    precio_clp INTEGER CHECK (precio_clp IS NULL OR precio_clp > 0),
    moneda TEXT NOT NULL DEFAULT 'CLP',
    impuestos_incluidos BOOLEAN,
    canal TEXT NOT NULL,
    tipo_precio TEXT NOT NULL CHECK (tipo_precio IN ('regular', 'promocional', 'combo')),
    vigencia_texto TEXT,
    vigencia_verificable BOOLEAN NOT NULL DEFAULT false,
    fecha_senal DATE NOT NULL,
    enlace TEXT,
    extractor_version TEXT NOT NULL,
    confianza NUMERIC(4,3) NOT NULL CHECK (confianza >= 0 AND confianza <= 1),
    comparable_equivalente BOOLEAN NOT NULL,
    requiere_revision BOOLEAN NOT NULL,
    estado_revision TEXT NOT NULL DEFAULT 'pendiente' CHECK (estado_revision IN ('pendiente', 'aprobada', 'rechazada')),
    revisado_por TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, observacion_id) REFERENCES mi_observaciones(empresa_id, id),
    FOREIGN KEY (empresa_id, competidor_id) REFERENCES mi_competidores(empresa_id, id),
    FOREIGN KEY (empresa_id, fuente_id) REFERENCES mi_fuentes(empresa_id, id)
);
CREATE INDEX mi_senales_consulta ON mi_senales (empresa_id, categoria, fecha_senal DESC);

CREATE TABLE mi_eventos_locales (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    titulo TEXT NOT NULL,
    organizador TEXT NOT NULL,
    url TEXT,
    fecha_inicio TIMESTAMPTZ NOT NULL,
    fecha_fin TIMESTAMPTZ,
    zona TEXT NOT NULL DEFAULT 'America/Santiago',
    vigencia_hasta DATE,
    capacidad_publicada INTEGER CHECK (capacidad_publicada IS NULL OR capacidad_publicada > 0),
    estado TEXT NOT NULL DEFAULT 'vigente' CHECK (estado IN ('vigente', 'cancelado')),
    motivo_cancelacion TEXT,
    registrado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);

CREATE TABLE mi_evento_propuestas (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    evento_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    titulo_actividad TEXT NOT NULL,
    turnos_requeridos INTEGER NOT NULL DEFAULT 1 CHECK (turnos_requeridos >= 1),
    aforo INTEGER NOT NULL CHECK (aforo > 0),
    stock_apto_verificado BOOLEAN NOT NULL DEFAULT true,
    costo_fijo_clp INTEGER NOT NULL CHECK (costo_fijo_clp >= 0),
    contribucion_unitaria_clp INTEGER NOT NULL CHECK (contribucion_unitaria_clp > 0),
    punto_equilibrio INTEGER NOT NULL CHECK (punto_equilibrio >= 0),
    estado TEXT NOT NULL CHECK (estado IN ('propuesta', 'bloqueada', 'aprobada', 'rechazada', 'requiere_revision')),
    motivo_bloqueo TEXT,
    propuesto_por TEXT NOT NULL,
    decidido_por TEXT,
    motivo_decision TEXT,
    clave TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, evento_id) REFERENCES mi_eventos_locales(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id)
);
CREATE UNIQUE INDEX mi_evento_propuestas_clave_uq ON mi_evento_propuestas (empresa_id, clave) WHERE clave IS NOT NULL;
