# Seguridad y defensa anti-abuso

Referencia de controles de seguridad implementados en `fadwa-platform` (`v0.6.2`). Para reporte de vulnerabilidades ver [`SECURITY.md`](../../SECURITY.md) y el ADR de QR en [`ADR-0020`](../adr/ADR-0020-qr-mesa-firmado-y-pin.md).

## 1. Defensa en profundidad

```mermaid
flowchart LR
    REQ["Petición entrante"] --> HDR["Observabilidad + X-Request-ID + Cabeceras seguras (nosniff, DENY, HSTS)"]
    HDR --> PATH{"Canal"}
    PATH -->|"Público (/api/v1/public/*)"| BEARER["Bearer de servicio (PUBLIC_API_TOKEN)"]
    BEARER --> RL["Rate limit IP independiente (lecturas 180/min · pedidos 60/min)"]
    RL --> QR["QR opaco 256 bits (token_hash HMAC) + PIN 4 dígitos HMAC + Bloqueo 5 fallos / 10 min"]
    QR --> MON["Monitor de abuso (abuso_publico + alerta_abuso_publico ERROR)"]

    PATH -->|"Interno (/cafeteria/*)"| ORIGIN["Validación Origin/CORS en mutaciones"]
    ORIGIN --> SID["Cookie HTTPOnly sid + FrenoDeLogins"]
    SID --> TOTP["2FA TOTP obligatorio (gerencia, administración, finanzas, compras, supervisor)"]
    TOTP --> SCOPE["Ámbito (empresa_id, sucursal_id) + Permiso por rol + 404 para recursos ajenos"]
    SCOPE --> AUD["Auditoría append-only sin secretos ni PII"]
```

## 2. Controles verificados en código y pruebas

| Superficie | Control implementado | Dónde |
|---|---|---|
| **Aislamiento multiempresa y multisucursal** | Todo registro lleva clave compuesta `(empresa_id, sucursal_id)`; un recurso de otra empresa/local responde `404` (nunca filtra existencia). | `servicio/core/permisos.py`, `servicio/migraciones/0101..0141` |
| **Autenticación y 2FA** | Sesiones en BD con cookie `HttpOnly`/`SameSite`, `FrenoDeLogins` por usuario y TOTP obligatorio (`403 segundo_factor_requerido`) para los 5 roles privilegiados. | `servicio/seguridad.py`, `servicio/cafeteria/rutas.py` |
| **API pública (`/api/v1/public/*`)** | Exige `Authorization: Bearer <PUBLIC_API_TOKEN>` en tiempo constante; jamás expone costo, stock, margen, receta, kardex, proveedor ni PII. | `servicio/public/auth.py`, `servicio/public/proyeccion.py` |
| **QR de mesa opaco + PIN** | Token aleatorio de 256 bits (`secrets.token_urlsafe(32)`); la BD solo almacena su HMAC (`mesas_qr.token_hash`) y el HMAC del PIN. Rechaza `mesaId` en claro, QR rotado, vencido o de otra sucursal (`422 qr_invalido`), bloquea tras 5 PIN erróneos por 10 min (`429 mesa_bloqueada`), impide duplicar cuenta abierta (`409 mesa_ocupada`) y permite cerrar canal por mesa (`409 qr_cerrado`). | `servicio/public/mesa_qr.py`, `servicio/public/tests/test_mesa_qr.py` |
| **Rate limit directo IP y alertas** | Presupuestos separados en platform para lecturas (`PUBLIC_READ_RATE_MAX`, default 180/min) y pedidos (`PUBLIC_ORDERS_RATE_MAX`, default 60/min) con `429 limite_tasa` + `Retry-After`. Registra `abuso_publico` sin secretos y emite `alerta_abuso_publico` al superar `PUBLIC_ABUSE_ALERT_UMBRAL`. | `servicio/public/limite.py`, `servicio/public/rutas.py`, `servicio/observabilidad.py` |
| **Detección de sondas y escalada** | `DetectorAmenazas` detecta rutas sonda (`.env`, `.git`, `wp-admin`, traversal) y ráfagas de 401/403/404/429; `DetectorEscalada` alerta ante 403 repetidos por actor autenticado. | `servicio/observabilidad.py` |
| **Gobernanza OSINT / IA** | Bloqueo de *prompt injection*, prohibición de cruzar datos OSINT con CRM de comensales y vista POS de solo lectura (`RF-085`). | `servicio/cafeteria/inteligencia_mercado.py` |
| **Identificadores robustos** | Todos los IDs nuevos utilizan UUID4 completo (128 bits); `orderToken` usa 192 bits aleatorios (`token_urlsafe(24)`). | `servicio/public/pedidos.py`, `servicio/cafeteria/*` |
