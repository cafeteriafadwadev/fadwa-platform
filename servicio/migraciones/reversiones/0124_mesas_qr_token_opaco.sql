-- Reversión de 0124_mesas_qr_token_opaco. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo.
-- El runner no lee esta carpeta. Se pierden los hashes de token y las expiraciones: los QR emitidos con token opaco
-- dejan de valer y hay que reimprimirlos. Antes de revertir hay que volver al código que firma el token (HMAC legible).
DROP INDEX mesas_qr_token_hash_uq;
ALTER TABLE mesas_qr DROP COLUMN token_hash, DROP COLUMN expira_en;
DELETE FROM schema_migrations WHERE version = '0124_mesas_qr_token_opaco';
