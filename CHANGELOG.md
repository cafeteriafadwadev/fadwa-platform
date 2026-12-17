# Registro de cambios

Formato basado en [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/). El contrato de la API pública (`contracts/public-api.yaml`) se versiona aparte y no cambia en esta versión (0.4.0-qr-mesa).

## [Sin publicar]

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
