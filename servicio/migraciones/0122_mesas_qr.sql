-- RF-050 / ADR-0020: QR de mesa firmado y PIN de presencia.
-- Una fila por mesa con QR emitido. `epoca` invalida los tokens anteriores al rotar; `pin_hash` es HMAC del PIN
-- (nunca el PIN); `activo` es el canal QR que caja puede cerrar; `fallos` y `bloqueada_hasta` frenan el adivinar el PIN.
-- Es estado operativo (se actualiza); cada emision, cierre y apertura queda en auditoria_operaciones (solo insercion).

CREATE TABLE mesas_qr (
    empresa_id TEXT NOT NULL,
    sucursal_id TEXT NOT NULL,
    mesa_id TEXT NOT NULL,
    epoca INTEGER NOT NULL DEFAULT 1 CHECK (epoca > 0),
    pin_hash TEXT NOT NULL,
    activo BOOLEAN NOT NULL DEFAULT true,
    fallos INTEGER NOT NULL DEFAULT 0 CHECK (fallos >= 0),
    bloqueada_hasta TIMESTAMPTZ,
    actualizado_por TEXT NOT NULL,
    actualizado_en TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (empresa_id, sucursal_id, mesa_id),
    FOREIGN KEY (empresa_id, sucursal_id, mesa_id) REFERENCES mesas(empresa_id, sucursal_id, id)
);
