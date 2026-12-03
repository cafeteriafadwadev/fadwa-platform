# Registro de decisiones

Las decisiones de Gerencia (D-01 a D-14) están en `specs/decisiones-2026-12-02.md`. Aquí van las técnicas (ADR) y los cambios de regla (CR).

## ADR-0001 · Monolito modular FastAPI + PostgreSQL sobre la base de Herencia

- Estado: ACEPTADO por Gerencia el 2026-12-03 (mensaje en el hilo del proyecto). Condición: Hotel y Cafetería comparten la base de Herencia, pero la cafetería se construye en directorios y archivos independientes. Resuelve DA-01.
- Contexto: hay dos líneas en platform (ver `IMPLEMENTATION_STATUS.md`). El prompt maestro prioriza el stack de Herencia (Next.js, FastAPI, PostgreSQL, Vercel, Railway). RF-003, RF-004 y RF-021 exigen transacciones ACID, unicidad y bloqueo que una simulación en memoria no demuestra.
- Decisión: una aplicación FastAPI (`servicio/`) con PostgreSQL 16, migraciones SQL numeradas (`servicio/migracion.py`), idempotencia por empresa y clave (`servicio/idempotencia.py`) y outbox transaccional en la misma base. Sin workers, colas externas ni bases adicionales hasta que una medición lo justifique.
- Consecuencias: #143 a #146 quedan como fuente de casos y reglas (ADAPT), no como runtime. Estructura: `servicio/core/` (empresas, sucursales, membresías, permisos, outbox, auditoría; sin reglas de vertical) y `servicio/cafeteria/` (operación, API `/cafeteria`, pruebas). Migraciones separadas por archivo: `0101_core_estructura.sql` y `0102_cafeteria_operacion.sql`. Lo del hotel no se copia a este repositorio.
- Costo: una base PostgreSQL y un servicio web en Railway; sin licencias.

## ADR-0002 · Harness con evidencia estructurada

- Estado: ACEPTADO técnicamente en el Incremento 0.
- `scripts/harness.py` ejecuta pytest y guarda por caso commit, ambiente, fecha, requisito, esperado, observado, duración y hallazgo en `evidence/runs/*.json`. CI levanta PostgreSQL 16 y sube la evidencia como artefacto. Las pruebas que necesitan base quedan SKIPPED sin `DATABASE_URL`, nunca PASS.
- Nota: las ramas #143 a #146 quitaron el workflow con el motivo de validar en local. Se restituye porque el Documento Maestro (cap. 10) exige integración continua para aceptar. Si Actions no está disponible para la cuenta, se registra en `BLOCKERS.md`.

## CR-0001 · Separar stock físico, comprometido, disponible y reconocido

- Estado: NO SOLICITADO. El prompt maestro pide distinguirlos; RF-020 excluye reservas obligatorias y D-04 retiró el bloqueo de pedidos por insumos (RF-073). El Incremento 1 solo registra el stock reconocido en kardex y muestra cuentas abiertas como información, sin comprometer stock. Cualquier compromiso exige un CR aprobado por Gerencia.

## ADR-0003 · Concurrencia e idempotencia del núcleo

- Estado: PROPUESTO con el Incremento 1.
- Cada comando corre en una transacción: bloquea la cuenta con `SELECT ... FOR UPDATE` y luego la unidad con `FOR NO KEY UPDATE` (orden fijo). La versión de la cuenta permite detectar cambios concurrentes (`version_esperada`).
- La autorización se evalúa antes de consultar la clave de idempotencia, para que una clave conocida no devuelva datos a quien no tiene ámbito.
- Unicidad en la base, no solo en código: salida por unidad, pago por referencia externa, guía por folio, evento de outbox por agregado.
- Tablas de evidencia (kardex, salidas, auditoría, versiones de producto) rechazan UPDATE y DELETE por trigger. Una corrección es un movimiento compensatorio.
