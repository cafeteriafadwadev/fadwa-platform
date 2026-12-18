# Semilla de carta comercial (snapshot real)

`fadwa-menu-snapshot-2026-12-18.json` es la captura fechada de
`https://www.cafeteriafadwa.com/api/menu` (7 categorías, 137 ítems activos,
8 con variantes / 11 filas).

Importación idempotente (borrador, **sin** publicar a la API pública):

```bash
python -m servicio.importar_carta \
  --empresa "$EMPRESA_ID" --sucursal CENTRO --migrar \
  --informe evidence/runs/cotejo-carta-2026-12-18.json
```

La publicación a `/api/v1/public/catalog` sigue el flujo RF-010
(`POST /cafeteria/catalogo/publicar`) con aprobación humana.
