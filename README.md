# fadwa-platform

Esqueleto de la operacion de Cafeteria Fadwa. No esta desplegado y no tiene base.

Repositorio: https://github.com/cafeteriafadwadev/fadwa-platform.

No es un clon de Hotel Herencia. La linea de referencia es el SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, solo como procedencia. La especificacion de trabajo es `../docs/sdd/Fadwa_SDD_v1.1_2026-12-02`.

Diagnostico y ADR: `../docs/fase-0/`.

## Contrato publico (ADR-0019)

- OpenAPI: `contracts/public-api.yaml` **version `0.3.1-orders-mesa`** (dueña: este repo).
- Prefijo `/api/v1/public` con Bearer `PUBLIC_API_TOKEN`:
  - `GET /catalog|categories|availability` — ultima `catalogo_revisiones` (no la carta operativa cruda); ETag/304.
  - `POST/GET /orders` — pedido en el nucleo real; `mesaId` opcional desde QR `?mesa=`; pago en el local.
- Publicar a la web: `publicar_catalogo_publico` (gerencia/admin). `publicar_producto` sigue siendo operativo del POS.
- Landing consume; no tiene DB operativa. Staging/www: `MENU_SOURCE=legacy` y pedidos apagados por defecto.

En **main** (`81958c5`): platform **#176** fusionado; landing **#33** (`340ae06`). RF-010 y RF-050 en **TESTED** (harness 230 PASS; E2E roles 79/79). No ACCEPTED: acta v1.1 sin firma. Staging: `MENU_SOURCE=legacy`, `ORDERS_ENABLED` off.

## Limites de este arbol

- Los paquetes de `backend/` legacy vacios no son el POS: el nucleo vive en `servicio/`.
- `workers/market-intelligence/` no recolecta nada. Osintgram no esta incluido.
- No hay semillas de los 138 productos publicados en inventario.

## Prueba y evidencia

```text
pip install -r requirements-dev.txt
python scripts/harness.py            # deja evidence/runs/<fecha>_<sha>.json
```

Las pruebas de PostgreSQL necesitan `DATABASE_URL_TEST` (servidor desechable). Sin ella quedan SKIPPED.
API publica + pedidos: `pytest servicio/public/tests -q` (con DB). E2E borde: `python scripts/e2e_public.py`.

## Control del proyecto

Estado: `IMPLEMENTATION_STATUS.md`. Trazabilidad: `REQUIREMENTS_TRACEABILITY_MATRIX.csv`. Reutilización: `REUSE_MATRIX.csv`. Decisiones: `DECISION_LOG.md`. Bloqueos: `BLOCKERS.md`. Riesgos: `RISK_REGISTER.md`. Pruebas: `TEST_PLAN.md`. Evidencia: `EVIDENCE_INDEX.md`. Aprendizaje: `LEARNING_LOG.md`.
