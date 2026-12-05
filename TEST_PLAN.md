# Plan de pruebas

Ejecutar con evidencia: `python scripts/harness.py`. Las pruebas de PostgreSQL necesitan `DATABASE_URL_TEST` apuntando a un servidor desechable; cada prueba crea y borra su propia base `*_test`.

| Nivel | Qué cubre | Dónde | Estado |
|---|---|---|---|
| Unitarias | reglas puras (reparto, cálculos) | `tests/`, `servicio/tests/` | activo |
| Integración PostgreSQL | migraciones, transacciones, restricciones | `servicio/tests/` | Incremento 1 |
| Idempotencia | misma clave y cuerpo repite; otro cuerpo da conflicto | CP-02.02, CP-03.02, CP-06.03 | Incremento 1 |
| Concurrencia | dos terminales sobre la misma cuenta o pago | CP-06.01, RF-003 | Incremento 1 |
| Aislamiento | empresa o sucursal ajena responde como inexistente | CP-01.04, CP-06.04 | Incremento 1 |
| Outbox y recuperación | fallo antes y después del commit | CP-06.02 | Incremento 1 |
| Caja y custodia | apertura única, cobros y reversas en el turno, retiro con custodio, arqueo, cierre con diferencias, relevo, concurrencia cobro/cierre, reversión de 0108 | CP-02.03, `servicio/cafeteria/tests/test_caja.py` | Incremento 3 |
| Restauración | respaldo y punto de control | CP-06.05 | Incremento 7 |
| Contratos | API pública sin costo ni stock | `tests/test_contract_shape.py` | activo |
| E2E, accesibilidad, visual, rendimiento, DAST | frontends y ambientes autorizados | por definir | BACKLOG |
| Evaluación de agentes | Incremento 6 | por definir | BACKLOG |

Cada prueba declara sus requisitos con `@pytest.mark.rf("RF-0xx", "CP-xx.xx")`. Un fallo se investiga y corrige; no se desactivan pruebas ni se cambian criterios.
