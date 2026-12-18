-- RF-050 / ADR-0020 (enmienda): el token del QR de mesa pasa de "firmado y legible" a "aleatorio y opaco".
-- `token_hash` es HMAC del token (nunca el token): una filtración de la base no entrega QR válidos y el token no
-- revela empresa, sucursal ni mesa. `expira_en` reemplaza a la expiración que antes viajaba dentro del token.
-- Los QR emitidos antes de esta migración quedan sin token_hash y dejan de valer: hay que emitirlos de nuevo.

ALTER TABLE mesas_qr
    ADD COLUMN token_hash TEXT,
    ADD COLUMN expira_en TIMESTAMPTZ;

CREATE UNIQUE INDEX mesas_qr_token_hash_uq ON mesas_qr (token_hash) WHERE token_hash IS NOT NULL;
