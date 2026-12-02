# fadwa-platform

Operacion de Cafeteria Fadwa. Hay un servidor HTTP con estado en memoria (sin base) y datos sinteticos; sin despliegue todavia.

Repositorio: https://github.com/cafeteriafadwadev/fadwa-platform (cuenta oficial de Fadwa).

No es un clon de Hotel Herencia. La linea de referencia es el SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, solo como procedencia. La especificacion de trabajo es `Fadwa_SDD_v1.1_2026-12-02`.

Diagnostico y ADR: `../../fase-0/`.

## Limites de este arbol

- Los paquetes de `backend/` estan vacios a proposito, salvo `procurement/` e `inventory/`: simulacion en memoria de RF-070 (importar factura y recibir), sin base ni DTE real. Ver `docs/RF-070-fixtures.md`. Crear la carpeta no implementa el POS.
- `workers/market-intelligence/` no recolecta nada. Osintgram no esta incluido.
- `contracts/public-api.yaml` es una propuesta 0.0.0, sin servidor.
- No hay semillas de los 138 productos publicados.

## Prueba

```text
python -m unittest discover -s tests
```

## Ejecutar en local

```text
ADMIN_TOKEN=elija-uno PORT=8080 python main.py
```

- `GET /health`, rutas `GET /api/v1/public/*` y `POST /api/v1/public/orders` (con `Idempotency-Key`).
- `/admin`: pagina de administracion; las llamadas a `/api/v1/admin/*` exigen la cabecera `X-Admin-Token`. Sin `ADMIN_TOKEN` queda deshabilitada.
- `SEED_SYNTHETIC=0` arranca sin catalogo. `PLATFORM_RUT` define el RUT receptor de facturas (por defecto, uno sintetico). `PUBLIC_ORIGIN` lista los origenes con CORS.
- El estado se pierde al reiniciar. No usa PostgreSQL (DA-01), pagos, DTE ni CORE reales.
