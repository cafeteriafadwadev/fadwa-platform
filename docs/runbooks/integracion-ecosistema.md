# Guía de integración del ecosistema Fadwa (`v0.6.0`)

`fadwa-platform` (FastAPI + PostgreSQL 16) es la **única fuente de verdad** operativa y de reglas. Las demás aplicaciones se integran por API sin duplicar lógica ni compartir tablas con el hotel.

## 1. Landing pública (`repos/fadwa-landing` → `fadwa-platform`)

- **Endpoints**: `GET /api/v1/public/catalog|categories|availability` y `POST/GET /api/v1/public/orders` (contrato `0.5.0`, admite `?branch=<sucursal_id>` para multisucursal RF-052).
- **0.5.0**: categorías comerciales (`subtitle`/`note`/`extra`/`position`), `description`/`note`/`variants`/`station` por ítem; pedidos admiten `variantId`. Landing debe consumir estos campos (PR complementario en `fadwa-landing`).
- **Activación en staging/producción (Railway)** (requiere decisión explícita B-14):
  1. En `fadwa-platform`: definir `PUBLIC_API_TOKEN`, `MESA_QR_SECRET` (≥32 caracteres) y `ORIGEN_LANDING`; aplicar migraciones `0101`–`0137`; importar snapshot de carta (`python -m servicio.importar_carta`, borrador) y **publicar** desde `/carta` tras revisión; **reemitir los QR de todas las mesas** (token opaco `0124`).
  2. En `fadwa-landing`: configurar `MENU_SOURCE=platform`, `ORDERS_ENABLED=1`, `PLATFORM_BASE_URL=<url_platform>` y el mismo `PUBLIC_API_TOKEN`; adaptar la carta a categorías comerciales y variantes.
- **Efecto**: los precios publicados en `/carta` se reflejan en la landing sin editar código; los pedidos web/QR entran directo a `/caja` y `/cocina`.

## 2. Puntos y fidelización (`legado/cafe/sistema_puntos` → `fadwa-platform`)

- **Paso 1 (reglas centralizadas)**: `sistema_puntos` consume las reglas versionadas desde `/fidelizacion/...` (`servicio/fidelizacion.py`), eliminando reglas fijas en el código cliente.
- **Paso 2 (ledger unificado, RF-051 / SDD-13)**:
  1. Ensayar la migración de saldos existentes con `POST /cafeteria/fidelizacion/migraciones/ensayo` y reconciliar (`discrepancia_puntos == 0`); activar con `POST /cafeteria/fidelizacion/migraciones/{id}/activar` tras cerrar VT-05.
  2. Operar altas, acumulaciones idempotentes por `referencia_venta`, reversas, canjes concurrentes (`FOR UPDATE`, sin sobregiro) y `opt-out` desde `/cafeteria/fidelizacion/*` y desde `/gestion` → **Fidelización y puntos**.

## 3. Frontend operativo y administrativo (`fadwa-platform/frontend`)

| Pantalla | Roles | Qué administra |
|---|---|---|
| `/caja` | Caja, Administración, Gerencia | Mesas, cuentas, comandas, cobros, comprobante interno, turnos y operación 100% sin conexión (ADR-0018) |
| `/cocina` | Producción, Administración, Gerencia | Monitor KDS por estación (`cocina`, `barra`, `vitrina`) |
| `/bodega` | Bodega, Caja, Producción, Compras, Supervisor, Administración, Finanzas, Gerencia | Stock por lote y ubicación, traslados, recepción física, conteos, temperaturas, **descongelación (RF-071)**, compras/facturas XML, pagos a proveedores/gastos, precios de mercado, correcciones y encargos |
| `/efectivo` | Compras, Administración, Finanzas, Gerencia, Auditoría | Retiros de caja, custodia, depósitos parciales/agrupados y **conciliación bancaria segregada (RF-074)** |
| `/carta` | Administración, Gerencia | Precios, publicación de carta pública, QR/PIN de mesas, **ciclo de vida/discontinuación (RF-073)**, **simulación de precios (RF-081)** y **promociones anti-merma (RF-082)** |
| `/gestion` | Administración, Finanzas, Gerencia, Auditoría | **Ventas y márgenes SDD-12 + estadísticas D-14 con CSV**, **Fidelización y puntos**, **Financiamiento (RF-005)**, **Mercado/fuentes/tendencias/eventos/experimentos/memoria (SDD-14)** y **Salud de integraciones (RF-063)** |
