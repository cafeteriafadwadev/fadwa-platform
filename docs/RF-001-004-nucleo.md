# Núcleo: RF-001, RF-002, RF-003, RF-004 y RF-060

Estado: simulación en memoria. Criterios: SDD-19 CA-19.01 a CA-19.05 y SDD-06 CP-06.01 a CP-06.04. No es el adaptador de CORE ni usa tablas del hotel; ADR-002 sigue pendiente.

| Requisito | Código | Qué se prueba |
|---|---|---|
| RF-001 | `backend/tenancy/scope.py` (`Directory`) | 5 sociedades, 2 unidades en una; sociedad sin POS compra por Compras |
| RF-002 | `ScopedStore` | mismo folio en dos empresas separado; id ajeno denegado igual que inexistente; adjunto y exportación ajenos negados |
| RF-060 | `allowed`, `require` | matriz por empresa, sucursal, adjunto y exportación; negar por defecto |
| RF-003 | `backend/payments/account.py` | 8 hilos pagan el total: solo uno aplica; versión vieja, sobrepago y clave con otro contenido se rechazan; saldo reproducido desde eventos |
| RF-004 | `backend/integrations/outbox.py` | fallo antes de confirmar sin efecto parcial; tras confirmar y antes de publicar se recupera una vez; tras respuesta externa se vincula sin repetir el cobro |

Límites: memoria, sin PostgreSQL ni migraciones (DA-01 abierto); la concurrencia usa un lock de proceso, no transacciones de base; el proveedor es un simulador; no hay RBAC conectado a identidad real; no cubre la salida de inventario por unidad al liquidar (RF-012) ni RF-061/062.
