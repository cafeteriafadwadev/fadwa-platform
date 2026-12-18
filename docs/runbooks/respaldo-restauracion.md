# Runbook de respaldo y restauración (RF-062, CP-06.05, CA-19.07)

Este runbook documenta el procedimiento verificado de respaldo lógico y restauración sobre PostgreSQL para el núcleo operacional de Fadwa (ventas, pagos, kardex/lotes, turnos y cierres diarios).

## Requisitos previos

- `pg_dump` y `psql` de la misma versión mayor del servidor PostgreSQL (PostgreSQL 16).
- `DATABASE_URL` de lectura sobre el origen y `DATABASE_URL_DESTINO` apuntando a una base limpia para el ensayo o recuperación.
- Los objetivos RPO/RTO definitivos dependen de la política acordada con Gerencia (**VT-06**).

## 1. Generar respaldo lógico

```bash
pg_dump --no-owner --no-privileges --format=plain --file=respaldo_punto_control.sql "$DATABASE_URL"
sha256sum respaldo_punto_control.sql > respaldo_punto_control.sql.sha256
```

## 2. Restaurar en base limpia

```bash
sha256sum -c respaldo_punto_control.sql.sha256
psql -v ON_ERROR_STOP=1 -q -f respaldo_punto_control.sql "$DATABASE_URL_DESTINO"
```

## 3. Verificación automatizada (CP-06.05)

La verificación programática de integridad está en `servicio/cafeteria/respaldo.py` (`fotografiar_estado`, `respaldar_sql`, `restaurar_sql`) y se ejecuta de forma repetible en:

```bash
pytest -q servicio/cafeteria/tests/test_respaldo_restauracion.py
```

Comprueba igualdad exacta entre origen y destino de:
- Cantidad, total y monto pagado de `cuentas`.
- Cantidad y monto aplicado de `pagos` confirmados.
- Cantidad de `salidas_inventario` y suma exacta de `movimientos_kardex`.
- `caja_turnos`, `caja_cierres_diarios` y conteo de `auditoria`.
