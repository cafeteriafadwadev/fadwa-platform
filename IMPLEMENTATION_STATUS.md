# Estado de implementación

Corte: 2026-12-02, Incremento 0. Fuente por requisito: `REQUIREMENTS_TRACEABILITY_MATRIX.csv`. Origen del código: `REUSE_MATRIX.csv`.

Estados: BACKLOG, READY, IN_PROGRESS, IMPLEMENTED, TESTED, EVIDENCE_REQUIRED, REVIEW_REQUIRED, ACCEPTED, BLOCKED, más SIMULATED, NOT_VERIFIED y RETIRED. Implementado no es aceptado.

| Estado | Requisitos |
|---|---|
| ACCEPTED | ninguno |
| IMPLEMENTED (PR abierto, pruebas en PostgreSQL) | RF-051 (PR #148) |
| SIMULATED (en memoria, PR abiertos #143 a #146) | RF-001 a RF-004, RF-010, RF-012, RF-032, RF-050, RF-070, RF-085 |
| NOT_VERIFIED (código de Herencia sin pruebas en Fadwa, PR #147) | RF-033, RF-034, RF-060, RF-061 |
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

Propuesta (ADR-0001, pendiente de aceptación): consolidar sobre la línea 2 y portar a ella los casos de la línea 1.
