-- RF-071 / SDD-08 (CA-08.01): condición de guardado del lote (historial) y descongelación por porciones.
-- Descongelar asigna porciones de un lote congelado: no crea stock (el kardex no cambia). Cada asignación guarda el inicio, el
-- plazo interno que dio la persona (no hay plazo sanitario por defecto: VT-07 sin protocolo aprobado), el vencimiento efectivo
-- (el menor entre inicio + plazo y la fecha límite del lote), el modo (`simulado` o `real`) y su responsable.
-- La clave de idempotencia es única por empresa: repetir la transición no duplica.

-- `lotes` es de solo inserción: la condición de guardado es un historial aparte; vale la última fila (sin filas: «ambiente»).
CREATE TABLE lote_condiciones (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    lote_id TEXT NOT NULL,
    condicion TEXT NOT NULL CHECK (condicion IN ('ambiente', 'refrigerado', 'congelado')),
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES lotes(empresa_id, id)
);
CREATE INDEX lote_condiciones_lote ON lote_condiciones (empresa_id, lote_id, id DESC);

CREATE TABLE descongelaciones (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    lote_id TEXT NOT NULL,
    insumo_id TEXT NOT NULL,
    porciones INTEGER NOT NULL CHECK (porciones > 0),
    modo TEXT NOT NULL CHECK (modo IN ('simulado', 'real')),
    plazo_horas INTEGER NOT NULL CHECK (plazo_horas > 0),
    iniciada_en TIMESTAMPTZ NOT NULL,
    vence_en TIMESTAMPTZ NOT NULL,
    estado TEXT NOT NULL DEFAULT 'asignada' CHECK (estado IN ('asignada', 'usada', 'descartada')),
    motivo TEXT,
    actor TEXT NOT NULL,
    clave TEXT,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    FOREIGN KEY (empresa_id, lote_id) REFERENCES lotes(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id) REFERENCES sucursales(empresa_id, id),
    CHECK (vence_en >= iniciada_en)
);
CREATE UNIQUE INDEX descongelaciones_clave_uq ON descongelaciones (empresa_id, clave) WHERE clave IS NOT NULL;
CREATE INDEX descongelaciones_lote ON descongelaciones (empresa_id, lote_id, estado);
