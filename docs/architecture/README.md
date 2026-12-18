# Arquitectura técnica de Fadwa Platform

Documento de referencia de la arquitectura implementada en `v0.6.2` (monolito modular en FastAPI + PostgreSQL 16 + frontend Next.js 16 + borde público sin estado en `fadwa-landing`). Complementa los ADRs de [`docs/adr/`](../adr/README.md) y el diagnóstico histórico de [`docs/fase-0/ARCHITECTURE_TO_BE.md`](../fase-0/ARCHITECTURE_TO_BE.md).

## 1. Vista por capas

```mermaid
flowchart TB
    subgraph Clientes["Clientes y Operación"]
        QR["Cliente en mesa (QR + PIN) / Web"]
        STAFF["Personal de local (Caja, Cocina, Bodega, Compras, Supervisor)"]
        MGMT["Gerencia, Administración, Finanzas y Auditoría"]
    end

    subgraph Borde["Borde y Presentación"]
        LANDING["fadwa-landing (borde público sin estado · contrato 0.5.0)"]
        NEXT["frontend/ (Next.js 16 · /caja offline, /cocina, /carta, /bodega, /efectivo, /gestion)"]
    end

    subgraph API["fadwa-platform · FastAPI (servicio/)"]
        MW["Middlewares: Observabilidad JSON + Request-ID + CORS/Origin + X-Ocurrido-En + Cabeceras seguras"]
        PUB["API Pública (/api/v1/public/*) · Bearer + Rate Limit IP + QR opaco HMAC + Monitor Abuso"]
        AUTH["Acceso y Permisos (Sesión HTTPOnly + 2FA TOTP + 9 roles + ámbito empresa/sucursal)"]
        DOM["Dominio Modular (servicio/cafeteria/*)"]
        OUT["Outbox, Auditoría append-only, Avisos y Web Push VAPID"]
    end

    subgraph Datos["Persistencia y Externos"]
        PG[("PostgreSQL 16 · 41 migraciones reversibles 0101..0141")]
        EXT["Integraciones externas (modo simulado hasta VT-01..VT-05): SII, Getnet, Nubox, Previred, sistema_puntos"]
    end

    QR --> LANDING
    STAFF --> NEXT
    MGMT --> NEXT
    LANDING -->|"HTTPS + Bearer + Idempotency-Key"| MW
    NEXT -->|"Cookie sid + TOTP + Idempotency-Key"| MW
    MW --> PUB
    MW --> AUTH
    PUB --> DOM
    AUTH --> DOM
    DOM --> PG
    DOM --> OUT
    OUT --> PG
    OUT -.->|"Simulado hasta VT-01..05"| EXT
```

## 2. Módulos de dominio (`servicio/cafeteria/` y `servicio/public/`)

| Bloque | Módulos principales | Migraciones | Responsabilidad |
|---|---|---|---|
| **Perímetro, acceso y roles** | `servicio/core/permisos.py`, `servicio/seguridad.py`, `servicio/google_oidc.py`, `servicio/rutas/acceso.py` | `0101` | Aislamiento por `empresa_id`/`sucursal_id`, sesiones, 2FA TOTP y 9 roles operativos |
| **Venta, KDS y operación** | `operacion.py`, `rutas.py`, `sin_conexion.py` | `0102`, `0103`, `0121` | Cuentas, líneas, unidades de consumo, comandas KDS, pagos, reversas y cola offline con `X-Ocurrido-En` |
| **Carta pública, QR y variantes** | `servicio/public/{proyeccion,pedidos,mesa_qr,limite,rutas}.py`, `importar_carta_menu.py`, `ciclo_vida_catalogo.py` | `0120`, `0124`, `0133`, `0137` | Revisiones publicadas inmutables, categorías comerciales y variantes (`0.5.0`), QR opaco 256 bits + PIN, multisucursal `?branch=` y rate limit IP |
| **Bodega, lotes FEFO y compras** | `lotes.py`, `abastecimiento.py`, `inventario.py`, `descongelacion.py`, `correcciones.py`, `encargos.py`, `precios.py`, `pagos_proveedores.py` | `0104`–`0107`, `0109`–`0111`, `0114`, `0116`–`0119`, `0123`, `0125`–`0126` | Recepción con cuarentena, FEFO por receta congelada, inventario bodega/cocina, descongelación por porciones, XML DTE proveedor, notas de crédito y encargos versionados |
| **Caja, custodia y tesorería** | `caja.py`, `custodia.py`, `avisos.py`, `push.py` | `0108`, `0112`, `0113`, `0115`, `0122`, `0135` | Turnos, arqueo, cierre diario con reapertura gerencial, custodia de retiros, depósitos con conciliación bancaria segregada y Web Push |
| **Inteligencia y dirección** | `inteligencia_interna.py`, `inteligencia_mercado.py`, `simulacion_precios.py`, `promociones.py`, `experimentacion.py`, `memoria.py`, `financiamiento.py` | `0128`–`0132`, `0134` | Márgenes históricos, quiebre de stock, D-14 sin descuentos/devoluciones, OSINT con gobernanza IA, simulaciones, promociones anti-merma, experimentos y financiamiento |
| **Fidelización y continuidad** | `fidelizacion_ledger.py`, `operabilidad.py`, `respaldo.py` | `0127`, `0136` | Ledger idempotente con `FOR UPDATE`, opt-out, ensayo de migración, bandeja de fallos con reintento y respaldo/restauración `pg_dump`→`psql` |
| **Integraciones simuladas** | `conciliacion_getnet.py`, `documentos_venta.py`, `credito.py`, `contabilidad_simulada.py`, `personal_simulado.py` | `0138`–`0141` | Flujos completos en modo `simulado` (Getnet, SII, crédito mensual, Nubox, Previred); modo `real` bloqueado hasta VT-01..VT-04 |

## 3. Reglas invariantes de diseño

1. **Idempotencia estricta**: todo comando de escritura exige `Idempotency-Key`; misma clave y mismo cuerpo retorna la respuesta previa sin duplicar; misma clave con otro cuerpo devuelve `409`.
2. **Solo inserción en evidencia crítica**: `kardex`, `auditoria_operaciones`, `producto_versiones`, `reversas_pago`, `temperaturas` y `lote_eventos` prohíben `UPDATE`/`DELETE` mediante triggers SQL.
3. **La publicación desacopla operación de clientes**: editar precios o importar carta (`python -m servicio.importar_carta`) nunca cambia lo que ve el público hasta publicar una revisión explícita (`RF-010`).
4. **Migraciones reversibles**: cada migración `0101`–`0141` en `servicio/migraciones/` tiene su script espejo en `servicio/migraciones/reversiones/` verificado por pruebas automatizadas.
