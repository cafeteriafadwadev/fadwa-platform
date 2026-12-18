# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). El contrato de la API pública (`contracts/public-api.yaml`) se versiona aparte (hoy 0.5.0).

## [Sin publicar]

### Agregado (inteligencia de negocio sobre fuentes abiertas)
- **OSINTgram experimental (RF-077)**: seguimiento comercial de cuentas de negocio vía HikerAPI, detrás de `OSINTGRAM_EXPERIMENTAL_HABILITADO` y `HIKERAPI_KEY`; solo métricas de publicación, sin ubicaciones ni personas.
- **Fuente `web_publica` (RF-077)**: lee cartas, promociones y catálogos abiertos respetando robots.txt y extrae líneas con precio. Migraciones `0142` y `0143`, reversibles.
- **Descubrimiento de competidores (RF-076)**: `POST /cafeteria/mercado/descubrir` busca negocios por categoría y zona en OpenStreetMap, sin límite de país o región; registra competidores y fuentes pendientes de aprobación.
- **Historias de usuario de inteligencia de negocio**: `docs/diseno/INTELIGENCIA_NEGOCIO_HISTORIAS.md` e issues IN-01 a IN-09.

### Agregado (cierre de integraciones, simuladas)
- **Conciliación Getnet (RF-041, SDD-02, SDD-11)**: lote sintético idempotente conciliado contra los pagos con tarjeta, diferencias con decisión humana, confirmación incierta pendiente sin duplicar el efecto, subtotal por turno. Migración `0138`. Modo real bloqueado hasta VT-03.
- **Documento de venta (RF-042, SDD-02, CP-02.04)**: un documento por pago (voucher, DTE simulado, transferencia sin tratamiento), sin duplicar, conciliación única del resultado incierto; no válido tributariamente. Migración `0139`. Bloqueado hasta VT-01.
- **Crédito empresarial: facturación mensual y cobranza (RF-014, RF-043, SDD-04)**: factura mensual por cliente y período, doble facturación rechazada, abonos de solo inserción, cuenta corriente y documentos simulados. Migración `0140`. Bloqueado hasta VT-02.
- **Contabilidad en Nubox y personal en Previred (RF-044, RF-045, SDD-16)**: lotes de exportación sin duplicar con reverso, turnos con historia, remuneraciones estimadas sin valor legal solo para gerencia. Migración `0141`. Bloqueado hasta VT-04.
- **Financiamiento empresarial (RF-005, SDD-18)** (`0128`), **simulación de precios (RF-081)** (`0129`), **experimentación comercial (RF-083)** (`0131`) y **memoria y aprendizaje (RF-084)** (`0132`), todos simulados y sin tocar carta ni precios.
- **Modelo de ramas**: solo `dev`, `qa` y `main`. La línea en memoria (#143 a #146) quedó archivada en las etiquetas `archivo/*`.

### Agregado
- **Colector autorizado de mercado (`api_oficial` / `manual`) y panel `/gestion → Mercado y eventos` completo (`RF-076`–`RF-078`, `RF-085`)**: nuevo módulo `servicio/cafeteria/colector_mercado.py` con protección SSRF (solo HTTPS público), parseo de Meta/Instagram Graph API comercial (`data[]`) y catálogos JSON públicos, bloqueo explícito de ejecución automática de `osintgram_experimental` por cumplimiento `RF-085`, endpoints `GET /cafeteria/mercado/observaciones`, `GET /cafeteria/mercado/senales` y `POST /cafeteria/mercado/fuentes/{id}/sincronizar`, y formularios completos en `frontend/app/gestion/mercado.js` (71 pruebas front PASS).
- **Paneles operativos completos en `/gestion` para integraciones simuladas (`frontend/app/gestion/`)**: nuevas pestañas **Getnet y DTE (sim.)** (`RF-041` / `RF-042`), **Crédito empresas (sim.)** (`RF-014` / `RF-043`) y **Nubox y personal (sim.)** (`RF-044` / `RF-045`) con aviso explícito de modo simulación, validaciones en `frontend/lib/gestion.js` y **26/26 rutas** verificadas contra OpenAPI (**70 pruebas PASS** en `frontend/tests/`).
- **Integraciones externas simuladas (migraciones `0138`–`0141`)**: conciliación Getnet (`RF-041`), documentos de venta (`RF-042`), crédito empresarial y facturación mensual (`RF-014`/`RF-043`), contabilidad Nubox (`RF-044`) y personal/Previred (`RF-045`); modo real bloqueado por configuración hasta evidencia VT-01..VT-04.
- **Carta comercial pública (contrato `0.5.0`)**: categorías comerciales (`subtitle`/`note`/`extra`/`position`), presentación de producto (`description`/`note`/`orden`/`externo_id`), variantes congeladas en la revisión publicada y `station` (estación de preparación). Migración `0137` reversible.
- **Importador idempotente** del snapshot real `database/seeds/carta/fadwa-menu-snapshot-2026-12-18.json` (7 categorías, 137 ítems, 11 variantes) vía `python -m servicio.importar_carta`; carga en borrador operativo **sin** autopublicar (RF-010).

### Corregido
- **Respaldo/restauración PG 16 ↔ dumps pg_dump 17+**: sanitiza `SET transaction_timeout` en dump y restore (`servicio/cafeteria/respaldo.py`).
- **Aislamiento de `test_importacion_productos`**: base desechable obligatoria con `DATABASE_URL_TEST` (v1-issue-11).

### Seguridad
- **Rate limit directo por IP y monitoreo de abuso en `/api/v1/public/*`** (`servicio/public/limite.py`, ADR-0020): presupuestos independientes de lectura (`PUBLIC_READ_RATE_MAX`, default 180/min) y envío de pedidos (`PUBLIC_ORDERS_RATE_MAX`, default 60/min) con respuesta `429 limite_tasa` + `Retry-After`, registro estructurado de eventos de abuso (`qr_invalido`, `pin_incorrecto`, `mesa_bloqueada`, `mesa_ocupada`, `qr_cerrado`, `limite_tasa`) sin exponer secretos y alerta `alerta_abuso_publico` al superar `PUBLIC_ABUSE_ALERT_UMBRAL`.
- Prueba dedicada de rechazo de **QR de otra sucursal** (`test_qr_de_otra_sucursal_se_rechaza_y_cada_sucursal_opera_aislada`, RF-050 + RF-052).

### Documentación y evidencia
- Incorporado el checklist de auditoría `docs/auditoria/PROMPT_EXPERTO_VERIFICACION_SDD.md` (actualizado al estado `v0.6.0`) e indexado junto con `docs/fase-0/` en `docs/README.md`.
- Incorporadas las corridas locales E2E (`e2e_vivo_*`, `e2e_carta_*`, `e2e_public_20261218T130739Z.json`, `e2e_roles_20261218T130755Z.json`) y actualizado `EVIDENCE_INDEX.md` con todas las ejecuciones de `2026-12-16` a `2026-12-18` (incluida la corrida `v0.6.0` de 401 PASS).

## [0.6.0] - 2026-12-18

### Agregado
- **Frontend administrativo y operativo completo (`frontend/`)**: nueva pantalla **`/gestion`** (Ventas y márgenes SDD-12 + estadísticas D-14 con descarga CSV, Fidelización y puntos con opt-out, Financiamiento empresarial, Competidores/fuentes/tendencias/eventos locales/experimentos/memoria y Salud de integraciones); conciliación bancaria segregada en **`/efectivo`**; pestaña **Descongelación por porciones** en **`/bodega`**; pestañas **Ciclo de vida / discontinuación** y **Simulación de precios y promociones** en **`/carta`**. 69 pruebas unitarias en `frontend/tests/` (46/46 rutas front↔back verificadas).
- **Custodia y conciliación bancaria de depósitos (RF-074, SDD-11, CA-11.01)**: conciliación segregada por Finanzas/Gerencia contra cartola bancaria con registro de excepciones y bloqueo de auto-conciliación. Ruta `POST /cafeteria/custodia/depositos/{deposito_id}/conciliar`, permiso `conciliar_depositos` y migración `0135` reversible.
- **Fidelización ledger de puntos y migración reconciliada (RF-051, SDD-13, CA-13.01)**: acumulación y reversa idempotentes por referencia de venta, canjes concurrentes con `FOR UPDATE` sin sobregiro, exclusión estricta por opt-out de campañas y ensayo de migración bloqueado ante discrepancias. Rutas `/cafeteria/fidelizacion/...` y migración `0136` reversible.
- **Respaldo y restauración verificada (RF-062, CP-06.05, CA-19.07)**: utilidad `servicio/cafeteria/respaldo.py`, runbook `docs/runbooks/respaldo-restauracion.md` y prueba automatizada `pg_dump` → `psql` que concilia ventas, pagos, kardex, turnos y cierres diarios.
- **Enrutamiento público multisucursal (RF-052, SDD-17, CA-17.02)**: parámetro opcional `?branch=<sucursal_id>` en `/api/v1/public/catalog|categories|availability|orders` para operar múltiples sucursales con cartas publicadas independientes.
- **Inteligencia de mercado y gobernanza de fuentes e IA (RF-076..RF-080, RF-085, SDD-14, CA-14.01..05 y CA-14.10)**: competidores y fuentes comerciales con segregación de aprobación, recolección OSINT con deduplicación, cuotas y manejo 429/401/403, normalización de señales sin inferir precios ausentes, análisis de tendencias sin doble conteo de locales, eventos locales con punto de equilibrio vs aforo y cancelación con revisión, y defensa contra prompt injection / vista POS de solo lectura. Rutas `/cafeteria/mercado/...` y migración `0134` reversible.
- **Inteligencia comercial interna y estadísticas D-14 (RF-075, RF-053, SDD-12, CA-12.01)**: métricas de unidades netas, margen histórico congelado, quiebre de stock vs disponible sin ventas, separación de cobranza diferida, exportación CSV con cobertura y estadísticas D-14 por día/semana/mes/hora/tipo sin descuentos ni devoluciones. Rutas `/cafeteria/inteligencia/...`.
- **Ciclo de vida del catálogo y discontinuación (RF-073, SDD-10, CA-10.01)**: evaluación de inactividad en ventana configurable (propuesta inicial 90 días), bloqueo por recetas vigentes u órdenes abiertas, archivo lógico diferenciando SKU temporal vs discontinuado sin borrado y reactivación autorizada. Rutas `/cafeteria/catalogo/ciclo-vida/...` y migración `0133` reversible.
- **Promociones y merma (RF-082, SDD-14, CA-14.07)**: política de margen mínimo aprobada por Gerencia, propuestas de descuento/combo sobre lotes aptos próximos a vencer con merma evitable y canibalización, aprobación segregada sin mutar carta. Rutas `/cafeteria/promociones/...` y migración `0130` reversible.
- **Financiamiento empresarial (RF-005, SDD-18), simulación de precios (RF-081, SDD-14), experimentación comercial (RF-083, SDD-14) y memoria y aprendizaje (RF-084, SDD-14)**: migraciones `0128`, `0129`, `0131` y `0132` reversibles en `dev`.
- **Operabilidad de integraciones (RF-063, SDD-19, CA-19.08)**: los fallos de un consumidor de la bandeja de salida quedan registrados con ámbito, operación e intentos (solo la clase del error, sin carga ni mensaje), al tercer intento sale un aviso a administración y gerencia, y una persona autorizada reintenta. Rutas `/cafeteria/operabilidad/...`, permisos `ver_operabilidad` y `reintentar_integracion`, runbook `docs/runbooks/operabilidad-integraciones.md` y migración `0127` reversible.
- **Descongelación por porciones (RF-071, SDD-08, CA-08.01)**: condición de guardado de cada lote y descongelación de porciones sin crear stock, con vencimiento efectivo, propuesta por FEFO y aprobación humana. Rutas `/cafeteria/descongelacion/...`, permiso `descongelar` (producción, bodega, administración). Simulada hasta que haya protocolo sanitario aprobado (VT-07). Migración `0126` con su reversión.

### Seguridad
- **Token de QR de mesa opaco** (ADR-0020, enmienda 2026-12-18): deja de ser un cuerpo legible firmado (`empresa|sucursal|mesa|época|exp`) y pasa a ser un string aleatorio de 256 bits (`secrets.token_urlsafe(32)`). La base guarda solo su HMAC (`mesas_qr.token_hash`) y la expiración (`expira_en`); la migración `0124` agrega ambas columnas. **Los QR ya impresos dejan de valer: hay que emitirlos de nuevo.**
- La respuesta pública `POST /orders` ya no devuelve `mesaId` (contrato `0.4.1-qr-opaco`).
- Ids internos nuevos con UUID4 completo (128 bits) en lugar de 48 a 64 bits truncados. Los ids existentes no cambian; los patrones `DOC-…` aceptan de 12 a 32 hex.

### Documentación
- README reescrito y actualizado a `0.6.0`: estado real, `/gestion`, 60 migraciones, pruebas (`401 PASS` backend / `69 PASS` front) y guía de integración (`docs/runbooks/integracion-ecosistema.md`).
- Runbooks nuevos: `docs/runbooks/operabilidad-integraciones.md`, `docs/runbooks/respaldo-restauracion.md` y `docs/runbooks/integracion-ecosistema.md`.
- Índices actualizados: `docs/README.md`, `docs/runbooks/README.md` y `evidence/README.md`.

### Pruebas
- Harness del backend: **401 PASS, 0 FAIL, 0 SKIPPED** (`evidence/runs/20261218T154805Z_78438ca6.json`).
- Frontend: **69 PASS, 0 FAIL** (`node --test tests/*.test.mjs`) + **46/46 rutas** front↔back verificadas.
- Landing (`fadwa-landing`): **50 PASS, 1 SKIPPED, 0 FAIL**.
- Estado de los requisitos implementables SDD v1.1: **TESTED**; ninguno **ACCEPTED** hasta la firma del Acta v1.1 de Gerencia.

## [0.5.0] - 2026-12-17

### Agregado
- **Carta y QR** (`/carta`, gerencia y administración): cambiar precio por local con versión nueva y receta copiada, ver qué difiere de la carta pública, publicar la carta con motivo, emitir/rotar el QR y PIN de cada mesa y cerrar o abrir sus pedidos por QR (RF-010, RF-050).
- Endpoints internos: `POST /cafeteria/sucursales/{s}/productos/{p}/precio`, `GET /cafeteria/sucursales/{s}/carta-publica`, `GET /cafeteria/sucursales/{s}/mesas-qr`. Emitir un QR devuelve además `enlace` y `qr_svg` si `ORIGEN_LANDING` está definido.
- **Comprobante interno imprimible** en caja (ancho de ticket, no tributario; RF-042 sigue bloqueado por VT-01).
- **Monitor fijo de cocina** (`/cocina?estacion=<cocina|barra|vitrina>&pantalla=1`): letra grande, sin menú, pantalla encendida.
- Hoja imprimible de **QR y PIN por mesa** (`scripts/qr_mesas.py`, `docs/qr-mesas-demo.html`, ignorada por git).
- `scripts/codigo_totp.py` (código 2FA de la demo), `scripts/e2e_carta.py` (E2E con Chrome visible, 12/12).
- Documentación: `docs/manual/Manual-de-usuario-Fadwa.{html,pdf}`, guía de prueba simplificada, mapa de direcciones y accesos en `docs/runbooks/demo-local.md`.
- `demo_local.py` acepta `DEMO_BASE` y `DEMO_PORT` para una demo aislada.

### Corregido
- La barra superior desbordaba en celular (390 px) en Caja, Cocina y Carta y QR.

### Pruebas
- Harness del backend: 254 PASS, 0 FAIL (244 base + 10 nuevas). Front: 64 pruebas.
- Estado de los requisitos: TESTED; ninguno ACCEPTED (falta la revisión de Gerencia).

## [0.4.x] - 2026-12-16
- API pública `/api/v1/public`, carta publicada por revisiones, pedidos públicos, QR de mesa firmado con PIN (ver `docs/bitacora/2026-12-16.md`).
