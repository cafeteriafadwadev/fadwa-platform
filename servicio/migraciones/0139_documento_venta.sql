-- RF-042 / SDD-02 (CP-02.04): documento de venta por pago. SIMULADO hasta VT-01 (modelo SII por RUT, guía y factura, pagos mixtos):
-- no hay emisión tributaria real. Cada documento nace marcado `simulado` y NO válido tributariamente (CHECK de base); un
-- documento «real» no se puede insertar. Un documento por pago (UNIQUE): un intento repetido no duplica. Tratamiento por medio:
--   tarjeta       -> `voucher` con la referencia del pago;
--   efectivo      -> `dte_simulado` con folio sintético (el circuito autorizado real queda pendiente de VT-01);
--   transferencia -> `sin_tratamiento`: no se emite hasta contrastarla con la matriz tributaria.
-- Una emisión con resultado incierto queda `pendiente_conciliacion` (sin folio) hasta conciliarla una sola vez.
-- Los eventos son de solo inserción: trazabilidad de venta -> pago -> documento.

CREATE TABLE documentos_venta (
    empresa_id TEXT NOT NULL,
    id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    cuenta_id TEXT NOT NULL,
    pago_id TEXT NOT NULL,
    medio TEXT NOT NULL CHECK (medio IN ('efectivo', 'tarjeta', 'transferencia')),
    tipo TEXT NOT NULL CHECK (tipo IN ('voucher', 'dte_simulado', 'sin_tratamiento')),
    estado TEXT NOT NULL CHECK (estado IN ('emitido', 'pendiente_conciliacion', 'rechazado', 'sin_tratamiento')),
    monto_clp INTEGER NOT NULL CHECK (monto_clp > 0),
    referencia TEXT,
    folio_simulado TEXT,
    simulado BOOLEAN NOT NULL DEFAULT true CHECK (simulado),
    valido_tributariamente BOOLEAN NOT NULL DEFAULT false CHECK (NOT valido_tributariamente),
    creado_por TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, id),
    UNIQUE (empresa_id, pago_id),
    FOREIGN KEY (empresa_id, pago_id) REFERENCES pagos(empresa_id, id),
    FOREIGN KEY (empresa_id, sucursal_id, cuenta_id) REFERENCES cuentas(empresa_id, sucursal_id, id),
    CHECK ((tipo = 'voucher') = (medio = 'tarjeta')),
    CHECK ((tipo = 'sin_tratamiento') = (estado = 'sin_tratamiento')),
    CHECK (folio_simulado IS NULL OR tipo = 'dte_simulado')
);
CREATE INDEX documentos_venta_cuenta ON documentos_venta (empresa_id, cuenta_id);

CREATE TABLE documento_venta_eventos (
    id BIGSERIAL PRIMARY KEY,
    empresa_id TEXT NOT NULL,
    documento_id TEXT NOT NULL,
    evento TEXT NOT NULL CHECK (evento IN ('creado', 'conciliado', 'rechazado')),
    estado TEXT NOT NULL,
    actor TEXT NOT NULL,
    creado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (empresa_id, documento_id) REFERENCES documentos_venta(empresa_id, id)
);
CREATE TRIGGER documento_venta_eventos_inmutables BEFORE UPDATE OR DELETE ON documento_venta_eventos
    FOR EACH ROW EXECUTE FUNCTION nucleo_solo_insercion();
