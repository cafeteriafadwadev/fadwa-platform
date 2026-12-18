-- Reversión de 0143_recolecciones_web_publica. Se ejecuta a mano, en una transacción, solo con aprobación y respaldo previo. El
-- runner no lee esta carpeta. Antes hay que eliminar o reasignar las recolecciones con adaptador `web_publica`.
ALTER TABLE mi_recolecciones DROP CONSTRAINT mi_recolecciones_adaptador_check;
ALTER TABLE mi_recolecciones ADD CONSTRAINT mi_recolecciones_adaptador_check
    CHECK (adaptador IN ('api_oficial', 'manual', 'osintgram_experimental'));
