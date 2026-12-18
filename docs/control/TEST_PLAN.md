# Plan de pruebas

Ejecución canónica con evidencia versionada: `python scripts/harness.py` (requiere `DATABASE_URL_TEST` apuntando a PostgreSQL 16; cada prueba crea y borra su propia base `*_test`).

| Nivel | Qué cubre | Dónde | Resultado vigente (`v0.6.2`) |
|---|---|---|---|
| **Unitarias de dominio puro** | Reglas sin BD, validadores de contratos, gobernanza OSINT/IA, ventana de tasa y monitor de abuso | `tests/`, `servicio/public/tests/test_limite_publico.py` | PASS |
| **Integración PostgreSQL 16** | 41 migraciones (`0101`–`0141`) + pruebas de reversión, transacciones, restricciones únicas, idempotencia, concurrencia (`FOR UPDATE`), aislamiento multiempresa/sucursal, outbox, caja, custodia, inventario FEFO, descongelación, ciclo de vida, inteligencia SDD-12/14, fidelización, financiamiento, respaldo `pg_dump`→`psql` e integraciones simuladas | `servicio/tests/`, `servicio/cafeteria/tests/`, `servicio/public/tests/` | **447 PASS, 0 FAIL, 0 SKIPPED** (`evidence/runs/20261218T171725Z_0948ae3d.json`) |
| **Contratos públicos (`0.5.0`)** | OpenAPI sin costo/stock/receta/PII, ETag/304, QR opaco, `?branch=`, variantes y `429 limite_tasa` | `tests/test_contract_shape.py`, `servicio/public/tests/` | PASS |
| **Frontend operativo (Next.js 16)** | Validaciones puras (caja, turno offline, bodega, carta, efectivo, gestión, roles) + compilación de producción `npx next build` | `frontend/tests/*.test.mjs` | **70 PASS** + `next build` OK |
| **Landing pública (`fadwa-landing`)** | Proyección pública sin fugas, matriz contra fixtures HTTP reales (`0.5.0`), rate limit de borde, UI de pedido y variantes (`variantId`) | `repos/fadwa-landing/tests/` | **51 PASS, 1 SKIPPED** (local `829727e`) |
| **E2E real (platform + landing)** | Flujo público de carta/pedido/cocina/caja/caída 503 y matriz completa de 9 roles + TOTP + QR + otra sucursal/empresa | `scripts/e2e_public.py`, `scripts/e2e_roles.py`, `scripts/e2e_carta.py` | **14/14** público · **104/104** roles · **12/12** carta |
| **CI automático (GitHub Actions)** | `ci/harness` (PostgreSQL 16 + Python 3.12) y `ci/frontend` (`npm test` + `npx next build`) en cada push/PR | `.github/workflows/ci.yml` | Verde (`run 50352744984`) |

Cada prueba declara sus requisitos con `@pytest.mark.rf("RF-0xx", "CP-xx.xx")`. Un fallo se investiga y corrige; no se desactivan pruebas ni se relajan criterios.
