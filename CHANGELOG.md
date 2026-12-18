# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). El contrato de la API pública (`contracts/public-api.yaml`) se versiona aparte (hoy 0.4.1-qr-opaco).

## [Sin publicar]

### Agregado
- **Operabilidad de integraciones (RF-063, SDD-19, CA-19.08)**: los fallos de un consumidor de la bandeja de salida quedan registrados con ámbito, operación e intentos (solo la clase del error, sin carga ni mensaje), al tercer intento sale un aviso a administración y gerencia, y una persona autorizada reintenta. Rutas `/cafeteria/operabilidad/...`, permisos `ver_operabilidad` y `reintentar_integracion`, runbook `docs/runbooks/operabilidad-integraciones.md` y migración `0127` reversible.
- **Descongelación por porciones (RF-071, SDD-08, CA-08.01)**: condición de guardado de cada lote y descongelación de porciones sin crear stock, con vencimiento efectivo, propuesta por FEFO y aprobación humana. Rutas `/cafeteria/descongelacion/...`, permiso `descongelar` (producción, bodega, administración). Simulada hasta que haya protocolo sanitario aprobado (VT-07). Migración `0126` con su reversión.

### Seguridad
- **Token de QR de mesa opaco** (ADR-0020, enmienda 2026-12-18): deja de ser un cuerpo legible firmado (`empresa|sucursal|mesa|época|exp`) y pasa a ser un string aleatorio de 256 bits (`secrets.token_urlsafe(32)`). La base guarda solo su HMAC (`mesas_qr.token_hash`) y la expiración (`expira_en`); la migración `0124` agrega ambas columnas. **Los QR ya impresos dejan de valer: hay que emitirlos de nuevo.**
- La respuesta pública `POST /orders` ya no devuelve `mesaId` (contrato `0.4.1-qr-opaco`).
- Ids internos nuevos con UUID4 completo (128 bits) en lugar de 48 a 64 bits truncados. Los ids existentes no cambian; los patrones `DOC-…` aceptan de 12 a 32 hex.

### Documentación
- README reescrito: estado real, manual de usuario, inicio rápido, direcciones de la demo, estructura, API pública, control del proyecto y reglas de trabajo.
- Índices nuevos: `docs/README.md` y `evidence/README.md`.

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
