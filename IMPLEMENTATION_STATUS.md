# Estado de implementación

Corte: 2026-12-03, Incremento 1 (rama `inc1/nucleo-transaccional`, apilada sobre #148 e Incremento 0). Fuente por requisito: `REQUIREMENTS_TRACEABILITY_MATRIX.csv`. Origen del código: `REUSE_MATRIX.csv`.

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
- Reverso de pagos: `revertir_pago` (administración y finanzas, con motivo; el pago original no cambia; `reversas_pago` de solo inserción, una por pago). Migración `0103_cafeteria_reversas_pago.sql`.
- Verificación en dos pasos: administración, finanzas y gerencia no operan la API de cafetería sin TOTP activado (403 `segundo_factor_requerido`). Reutiliza el TOTP de Herencia.
- Consultas de pantalla: carta, mesas, cuentas abiertas, detalle de cuenta, pendientes por estación (KDS) y ámbito del usuario (`/cafeteria/yo`).
- Front operacional (`frontend/`, Next.js 16): ingreso con código TOTP, caja (mesas, carta, envío a cocina, cancelación, cobro con vuelto) y cocina/barra (pendientes cada 5 s, Listo, Entregado). Cada acción lleva una clave de idempotencia que se reusa al reintentar. El front no calcula montos. Despliegue: Vercel con `BACKEND_URL` hacia Railway (sin configurar; B-03).
- Demo local con datos sintéticos: `scripts/demo_local.py` (solo PostgreSQL local).
- Pruebas: `servicio/cafeteria/tests/test_operacion.py` (25), `servicio/cafeteria/tests/test_api.py` (3), `frontend/tests` (13, `node --test`). Recorrido manual en navegador el 2026-12-03 (ingreso, mesa, envío, cocina, cobro con vuelto, rechazo por rol): `evidence/capturas/20261203_inc1_caja_mesa_pagada.jpg`.

- Operación sin conexión (RF-062, CP-06.03): la caja guarda en el equipo abrir cuenta, agregar productos y enviar a cocina, con la misma clave de idempotencia del intento original (`frontend/lib/cola.js`). Al volver la conexión envía en orden y sin duplicar; los rechazos quedan visibles como conflictos. Los cobros no se guardan sin conexión. Carta y mesas se muestran desde la última copia conocida. Ensayo en navegador el 2026-12-03 cortando el servidor: Mesa 5 abierta y pedida sin conexión, sincronizada al volver; la cola reenviada dos veces dejó una cuenta y una comanda por estación (`evidence/capturas/20261203_inc1_caja_sin_conexion.jpg`).

Pendiente: respaldo y restauración probada (CP-06.05) y la política de operación sin internet acordada en VT-06 antes del piloto. Apertura y cierre de caja quedan en el Incremento 3.
