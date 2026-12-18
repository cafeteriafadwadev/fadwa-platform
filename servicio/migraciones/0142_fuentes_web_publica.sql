-- RF-077 / CA-14.02: nuevo método de fuente `web_publica` (páginas comerciales abiertas: carta, promociones, catálogo).
-- Solo amplía el CHECK del método; no cambia datos. Misma gobernanza que las otras fuentes (aprobación, licencia, cuotas).
ALTER TABLE mi_fuentes DROP CONSTRAINT mi_fuentes_metodo_check;
ALTER TABLE mi_fuentes ADD CONSTRAINT mi_fuentes_metodo_check
    CHECK (metodo IN ('api_oficial', 'manual', 'osintgram_experimental', 'web_publica'));
