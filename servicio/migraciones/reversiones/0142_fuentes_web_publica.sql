-- Reversión de 0142_fuentes_web_publica. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El runner
-- no lee esta carpeta. Antes hay que reasignar o eliminar las fuentes con método `web_publica`, o el CHECK fallará.
ALTER TABLE mi_fuentes DROP CONSTRAINT mi_fuentes_metodo_check;
ALTER TABLE mi_fuentes ADD CONSTRAINT mi_fuentes_metodo_check
    CHECK (metodo IN ('api_oficial', 'manual', 'osintgram_experimental'));
