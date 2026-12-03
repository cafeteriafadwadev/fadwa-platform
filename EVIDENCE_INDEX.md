# Índice de evidencia

Cada ejecución del harness deja `evidence/runs/<fecha>_<sha>.json`. CI la sube como artefacto `evidencia-<sha>`.

| Fecha UTC | Commit | Ambiente | Alcance | Resultado | Archivo |
|---|---|---|---|---|---|
| 2026-12-02 21:45 | 9164cd2 (rama inc1) | local, PostgreSQL 16.2, Python 3.12 | suite completa: `tests/` y `servicio/tests` | 52 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261202T214548Z_9164cd2c.json` |
| 2026-12-02 21:32 | ea6181f (PR #148; árbol modificado solo por copiar el harness) | local, PostgreSQL 16.2, Python 3.12 | `servicio/tests` fidelización | 25 PASS, 0 FAIL | `evidence/runs/20261202T213216Z_ea6181fa_pr148.json` |

Ejecuciones sin archivo (registro manual, 2026-12-02, Python 3.14 local):

| Alcance | Resultado |
|---|---|
| platform main `tests/` | 3 PASS |
| platform rama #146 `tests/` | 67 PASS |
| fadwa-landing main `tests/` | 4 PASS |
| Herencia 1b8ab6a `verticales/cafeteria/incremento1` | 19 PASS |
| Herencia 1b8ab6a `core/incremento1` | 13 PASS, 1 FAIL (B-08) |

Prueba de discriminación (2026-12-02, manual): quitando el `FOR UPDATE` de la cuenta, 2 de las 3 pruebas de concurrencia fallan en 3 de 3 ejecuciones; con el bloqueo vuelven a PASS.
