# Registro de riesgos

Corte: 2026-12-18 (`v0.6.2`).

| ID | Riesgo | Prob. | Impacto | Mitigación implementada / pendiente | Estado |
|---|---|---|---|---|---|
| R-01 | Salida de inventario duplicada por reintentos o concurrencia | Baja | Alto | Restricción única por `(empresa_id, sucursal_id, unidad_consumo_id)` y pruebas concurrentes en PostgreSQL 16 | Mitigado |
| R-02 | Cobro duplicado ante respuesta incierta | Baja | Alto | `Idempotency-Key` obligatoria con conflicto 409 ante cuerpo distinto + conciliación de pagos/documentos inciertos | Mitigado |
| R-03 | Fuga de datos entre empresas o sucursales | Baja | Alto | Ámbito derivado en servidor, FK compuestas `(empresa_id, sucursal_id)`, recurso ajeno responde 404 y QR de otra sucursal responde 422 `qr_invalido` | Mitigado |
| R-04 | Dos líneas de código divergentes en platform | — | — | PR #143–#146 cerrados según ADR-0001; toda la operación consolidada en `servicio/` | Cerrado |
| R-05 | Abuso del canal público (`/api/v1/public/*` y QR de mesa) | Media | Alto | Token QR opaco de 256 bits (`token_hash` HMAC), PIN 4 dígitos HMAC con bloqueo 10 min tras 5 fallos, rate limit directo por IP en platform (lecturas/pedidos) y alerta `alerta_abuso_publico`; pendiente display de PIN rotativo (B-13) y mover contadores a Redis si escala a >1 réplica | Parcialmente mitigado |
| R-06 | Reglas tributarias o bancarias aplicadas sin VT-01..VT-04 | Baja | Alto | Adaptadores de SII, Getnet, Nubox y Previred bloqueados en modo `simulado` por configuración y etiquetados explícitamente en `/gestion` | Mitigado |
| R-07 | Pérdida de continuidad ante caída de red o fallo de BD | Baja | Alto | Caja offline-first (`cola.js` + `X-Ocurrido-En` + service worker), respaldo/restauración verificada `pg_dump` → `psql` (RF-062) y bandeja de operabilidad con reintentos (RF-063) | Mitigado |
| R-08 | Desfase entre `fadwa-platform` (`0.5.0`) y `fadwa-landing` en producción | Media | Medio | Contrato y variantes ya implementados y probados en local (`829727e`), pendientes de `push` (B-15) y despliegue conjunto | Abierto |
