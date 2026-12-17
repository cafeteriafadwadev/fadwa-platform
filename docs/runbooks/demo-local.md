# Runbook · deploy local de demo y pruebas

Solo para la máquina de desarrollo, con datos sintéticos. No es un runbook de producción (no existe; ver `ROLLBACK_PLAN.md` de fase 0).

## Requisitos
- PostgreSQL local (el del workspace corre en `127.0.0.1:5433`) y `DEMO_PG` en el `.env` universal de la raíz del workspace.
- Python con `requirements-dev.txt`, Node para el frontend, Chrome y Playwright para el E2E en vivo.
- El `.env` raíz lo leen platform y landing solos (`servicio/entorno.py`, `backend/entorno.py`). Claves usadas: `DEMO_PG`,
  `DEMO_CLAVE`, `DEMO_TOTP`, `PUBLIC_API_TOKEN`, `PUBLIC_SUCURSAL_ID`, `BACKEND_URL`; opcional `MESA_QR_SECRET`
  (si falta, la demo deriva uno de `DEMO_CLAVE`). Nunca se imprimen valores.

## Levantar (tres terminales)

| Servicio | Carpeta | Comando | URL |
|---|---|---|---|
| Platform (API + base `fadwa_demo`) | `fadwa-platform` | `python scripts/demo_local.py` | http://127.0.0.1:8000 |
| Landing (cliente) | `fadwa-landing` | `MENU_SOURCE=platform ORDERS_ENABLED=1 PORT=8080 python backend/server.py` | http://127.0.0.1:8080 |
| Frontend operativo | `fadwa-platform/frontend` | `BACKEND_URL=http://127.0.0.1:8000 npm run dev -- -p 3001` | http://127.0.0.1:3001 |

En PowerShell define las variables con `$env:MENU_SOURCE='platform'` antes del comando. Los flags de la landing se dejan activos **solo en
este proceso local**; en staging y producción siguen apagados.

Usuarios: `cajera`, `cocina`, `bodega`, `administra` (con TOTP), `compras`, `gerente`, `supervisora`. Clave: `DEMO_CLAVE`.
Código TOTP del momento: `python -c "import sys;sys.path.insert(0,'.');sys.path.insert(0,'scripts');import demo_local;from servicio import totp;print(totp.codigo(demo_local.DEMO_TOTP))"`.

## Operaciones de demo
- **Código de verificación (2FA):** `python scripts/codigo_totp.py` imprime el código de 6 dígitos del momento (caduca cada 30 s). La semilla `DEMO_TOTP` vive en el `.env` raíz.
- **Monitor fijo de cocina:** `/cocina?estacion=barra&pantalla=1` (o `cocina`, `vitrina`) deja la pantalla sin menú, con letra grande y sin apagarse. Un monitor por estación.
- **Comprobante interno:** en `/caja`, con la cuenta pagada, «Imprimir comprobante» (ancho de ticket; no es boleta ni factura).
- **Carta y QR:** `/carta` (gerencia y administración). E2E: `python scripts/e2e_carta.py`; si el front corre en otro puerto, agrégalo a `ORIGEN_FRONT` al levantar la API.
- **QR y PIN de una mesa:** `python scripts/qr_mesas.py M2 M5` emite (y rota) y deja la hoja imprimible `qr-mesas-demo.html` en la
  carpeta del workspace. La URL del cliente es `http://127.0.0.1:8080/carta.html?m=<token>`; el PIN se escribe en la pantalla.
- **Cambiar un precio / publicar la carta:** `python scripts/demo_cambiar_precio.py espresso 2500 [--publicar]`.
- **Guía de prueba manual:** `docs/guia-prueba-manual.html`. Se sirve con `python -m http.server 8090 --bind 127.0.0.1` desde `docs/` y se abre en http://127.0.0.1:8090/guia-prueba-manual.html.
- **Puerto del front operativo:** si el 3001 está ocupado (Docker lo usa en este PC), levántalo en el 3002 y agrega ese origen a `ORIGEN_FRONT` al iniciar la API (`ORIGEN_FRONT=http://127.0.0.1:3001,http://127.0.0.1:3002 python scripts/demo_local.py`); sin eso el login responde 403.

## Pruebas automáticas
- Platform: `python scripts/harness.py --env local` (toma `DEMO_PG` solo para crear bases desechables; escribe evidencia en `evidence/runs/`).
- Landing: `python -m unittest discover -s tests`.
- E2E con procesos reales y base desechable: `scripts/e2e_public.py --landing <ruta>` y `scripts/e2e_roles.py --landing <ruta>`.
- E2E **en vivo** con Chrome visible, contra la demo ya levantada: `python scripts/e2e_vivo.py` (`--rapido` quita las pausas).
- Regenerar el contrato y los fixtures de landing desde un platform real: `python scripts/regenerar_contrato_landing.py --landing <ruta>`.

## Problemas conocidos
- **El login no navega** (la URL queda en `/?`): el frontend de desarrollo bloquea `127.0.0.1`. La clave `allowedDevOrigins` ya está en
  `frontend/next.config.mjs`, pero Next **reinicia solo** al cambiar de rama y puede volver a bloquear; reinicia el frontend a mano.
- Un E2E en vivo deja cuentas liquidadas y pedidos de prueba en la demo. Es dato sintético.
- Las corridas fallidas del E2E dejan cuentas abiertas en alguna mesa: libérala cobrándola en caja.
- El E2E en vivo necesita una mesa libre; si no hay, aborta con un mensaje claro.

## Cerrar el día
Detén los tres procesos (Ctrl+C en cada terminal). La base `fadwa_demo` se conserva; para empezar de cero, bórrala y vuelve a ejecutar
`demo_local.py`.
