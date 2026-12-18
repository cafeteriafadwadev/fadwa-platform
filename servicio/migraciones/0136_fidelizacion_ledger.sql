-- RF-051 / SDD-13 (CA-13.01): ledger de puntos de fidelización, canje concurrente sin sobregiro, opt-out de campañas
-- y ensayo de migración reconciliada.
-- Reglas clave en la base:
-- * `saldo_puntos >= 0` + bloqueo `FOR UPDATE` al canjear: canjes concurrentes nunca sobregiran.
-- * `fidelizacion_movimientos` es de solo inserción; `UNIQUE (empresa_id, tipo, referencia_venta)` garantiza que
--   una venta o reversa repetida afecta puntos una sola vez.
-- * `opt_out_campanas = true` excluye al socio de cualquier campaña.
-- * `fidelizacion_migraciones` bloquea activación si existe discrepancia entre saldo esperado y migrado.

CREATE TABLE fidelizacion_socios (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    identificador TEXT NOT NULL,
    nombre TEXT NOT NULL,
    nivel TEXT NOT NULL DEFAULT 'bronce',
    saldo_puntos INTEGER NOT NULL DEFAULT 0 CHECK (saldo_puntos >= 0),
    opt_out_campanas BOOLEAN NOT NULL DEFAULT false,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, identificador)
);

CREATE TABLE fidelizacion_movimientos (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    socio_id TEXT NOT NULL,
    tipo TEXT NOT NULL CHECK (tipo IN ('acumulacion', 'canje', 'reversa', 'migracion')),
    puntos INTEGER NOT NULL CHECK (puntos <> 0),
    referencia_venta TEXT,
    version_reglas INTEGER,
    motivo TEXT NOT NULL DEFAULT '',
    actor TEXT NOT NULL,
    clave TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, socio_id) REFERENCES fidelizacion_socios(empresa_id, id)
);
CREATE UNIQUE INDEX fid_mov_ref_unica ON fidelizacion_movimientos (empresa_id, tipo, referencia_venta)
    WHERE referencia_venta IS NOT NULL;
CREATE UNIQUE INDEX fid_mov_clave_unica ON fidelizacion_movimientos (empresa_id, clave)
    WHERE clave IS NOT NULL;
CREATE INDEX fid_mov_socio ON fidelizacion_movimientos (empresa_id, socio_id, creado_en DESC);
CREATE TRIGGER fid_movimientos_inmutables BEFORE UPDATE OR DELETE ON fidelizacion_movimientos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();

CREATE TABLE fidelizacion_migraciones (
    empresa_id TEXT NOT NULL REFERENCES empresas(id),
    id TEXT NOT NULL,
    origen TEXT NOT NULL,
    socios_esperados INTEGER NOT NULL CHECK (socios_esperados >= 0),
    socios_migrados INTEGER NOT NULL CHECK (socios_migrados >= 0),
    puntos_esperados INTEGER NOT NULL CHECK (puntos_esperados >= 0),
    puntos_migrados INTEGER NOT NULL CHECK (puntos_migrados >= 0),
    discrepancia_puntos INTEGER NOT NULL,
    estado TEXT NOT NULL CHECK (estado IN ('ensayo_ok', 'bloqueada_discrepancia', 'activada')),
    aprobado_por TEXT,
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id)
);
