# Estado de implementación

Corte: 2026-12-02, Incremento 1 (rama `inc1/nucleo-transaccional`, apilada sobre #148 e Incremento 0). Fuente por requisito: `REQUIREMENTS_TRACEABILITY_MATRIX.csv`. Origen del código: `REUSE_MATRIX.csv`.

Estados: BACKLOG, READY, IN_PROGRESS, IMPLEMENTED, TESTED, EVIDENCE_REQUIRED, REVIEW_REQUIRED, ACCEPTED, BLOCKED, más SIMULATED, NOT_VERIFIED y RETIRED. Implementado no es aceptado.

| Estado | Requisitos |
|---|---|
| ACCEPTED | ninguno (falta CI, revisión técnica y aceptación humana) |
| TESTED (PostgreSQL 16 local, 52 PASS) | RF-001, RF-002, RF-003, RF-004, RF-010, RF-011, RF-012, RF-013, RF-015, RF-020, RF-021, RF-060 (RBAC por ámbito), RF-061 |
| IMPLEMENTED (PR abierto, pruebas en PostgreSQL) | RF-051 (PR #148) |
| IN_PROGRESS | RF-025 (solo costo desconocido = NULL) |
| SIMULATED | RF-014 (guía simulada hasta VT-02); en memoria en #143 a #146: RF-032, RF-050, RF-070, RF-085 |
| NOT_VERIFIED (código de Herencia sin pruebas en Fadwa, PR #147) | RF-033, RF-034, MFA de RF-060 |
| BLOCKED | RF-041 (VT-03), RF-042 (VT-01), RF-043 (VT-02), RF-044 y RF-045 (VT-04) |
| RETIRED | RF-073 (D-04) |
| BACKLOG | el resto |

## Repositorios

| Repo | main | Ramas abiertas | CI | Despliegue |
|---|---|---|---|---|
| fadwa-platform | 09eaddf (PR #149) | #143 a #148, encadenados en dos líneas | ci.yml en main; las ramas #143 a #146 lo quitaron | sin despliegue |
| fadwa-landing | 7e958e9 | ninguna | ci.yml | Railway (borde de la carta), sin reemplazar el dominio público |

Dos líneas de trabajo divergentes en platform:

1. #143 → #144 → #145 → #146: servidor con biblioteca estándar y estado en memoria. 67 pruebas PASS (local, 2026-12-02).
2. #147 → #148: servicio FastAPI + PostgreSQL tomado de Herencia `1b8ab6a`. #148: 25/25 PASS en PostgreSQL 16 local (`evidence/runs/20261202T213216Z_ea6181fa_pr148.json`). #147 no trae pruebas propias.

ADR-0001 aceptado el 2026-12-03: consolidar sobre la línea 2 y portar a ella los casos de la línea 1.

## Incremento 1 · núcleo transaccional

- Esquema: `servicio/migraciones/0101_core_estructura.sql y 0102_cafeteria_operacion.sql` (empresas, unidades, sucursales, membresías, insumos, carta versionada, mesas, cuentas, líneas, unidades de consumo, comandas, pagos, guías, salidas, kardex, outbox, auditoría).
- Comandos: `servicio/cafeteria/operacion.py`. Permisos: `servicio/core/permisos.py`. API: `servicio/cafeteria/rutas.py` (`/cafeteria/...`, exige `Idempotency-Key`).
- Invariantes con respaldo en la base: una salida por unidad de consumo (`salida_unica_por_unidad`), una referencia externa por medio y empresa, FK compuestas por empresa y sucursal, kardex, salidas, auditoría y versiones de producto de solo inserción.
- Pruebas: `servicio/cafeteria/tests/test_operacion.py` (22) y `servicio/cafeteria/tests/test_api.py` (2). Evidencia: `evidence/runs/20261202T214548Z_9164cd2c.json`.

Pendiente dentro del Incremento 1: pantalla de caja y KDS (frontend), MFA obligatorio para administración (reutilizar TOTP de #147), reverso de pagos, operación sin conexión (RF-062), apertura y cierre de caja (Incremento 3).
