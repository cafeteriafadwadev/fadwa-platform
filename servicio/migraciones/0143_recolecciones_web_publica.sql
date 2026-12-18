-- Completa 0142: el adaptador de una recolección también admite `web_publica` (RF-077). Solo amplía el CHECK; no cambia datos.
ALTER TABLE mi_recolecciones DROP CONSTRAINT mi_recolecciones_adaptador_check;
ALTER TABLE mi_recolecciones ADD CONSTRAINT mi_recolecciones_adaptador_check
    CHECK (adaptador IN ('api_oficial', 'manual', 'osintgram_experimental', 'web_publica'));
