# Fadwa Platform

[![CI](https://github.com/cafeteriafadwadev/fadwa-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/cafeteriafadwadev/fadwa-platform/actions/workflows/ci.yml)
![versión](https://img.shields.io/badge/versi%C3%B3n-0.5.0%20pre--release-b69143)
![python](https://img.shields.io/badge/python-3.12-1f6f70)

Plataforma de operación de **Cafetería Fadwa**: pedidos por QR de mesa, cocina y barra, caja con comprobante interno, carta y precios, y abastecimiento. API en FastAPI y PostgreSQL, con un front operativo en Next.js.

> **Estado:** versión [0.5.0](CHANGELOG.md), en **validación funcional** sobre una demo local con datos de ejemplo. Los requisitos están probados (*TESTED*), ninguno aceptado aún por Gerencia. **No está desplegada en producción** y no se conecta a la web oficial `www.cafeteriafadwa.com`.

## Manual de usuario

Para usar la plataforma, empieza por el manual, con capturas y diagramas:

- **[Manual de usuario (PDF)](docs/manual/Manual-de-usuario-Fadwa.pdf)** · [versión web](docs/manual/Manual-de-usuario-Fadwa.html)
- [Guía corta de prueba paso a paso](docs/guia-prueba-manual.html) (un pedido de punta a punta en 10 pasos)

## Qué hace

| Puesto | Pantalla | Qué permite |
|---|---|---|
| Cliente | Web pública con el QR de su mesa | Ver la carta, pedir con el PIN de la mesa y seguir su pedido |
| Cocina y barra | `/cocina` y monitor fijo por estación | Ver pedidos, marcar «Listo» y «Entregado» |
| Caja | `/caja` | Abrir mesas, tomar pedidos, cobrar, imprimir **comprobante interno** y llevar el turno |
| Gerencia y administración | `/carta` | Cambiar precios, publicar la carta, emitir y rotar los QR y PIN de las mesas |
| Abastecimiento | `/bodega`, `/efectivo` | Inventario por lotes, compras, recepción, precios de mercado y custodia de efectivo |

**Todavía no hace** (ver [manual, sección 11](docs/manual/Manual-de-usuario-Fadwa.pdf)): boleta electrónica del SII (el comprobante es interno), conciliación con Getnet, carga de la carta real con recetas (la demo trae 6 productos de ejemplo), pantalla táctil de autoservicio ni delivery.

## Inicio rápido (demo local)

Requisitos: Python 3.12, Node 22, un PostgreSQL local y Chrome (solo para las pruebas E2E).

```bash
pip install -r requirements-dev.txt
cd frontend && npm install && cd ..

# 1. Variables: copia .env.example a .env y completa DEMO_PG (PostgreSQL local), DEMO_CLAVE y DEMO_TOTP
# 2. Sistema (API + base de demo sembrada), en http://127.0.0.1:8000
python scripts/demo_local.py
# 3. Front operativo, en http://127.0.0.1:3002
cd frontend && BACKEND_URL=http://127.0.0.1:8000 npm run dev -- -p 3002
```

La API acepta el login del front solo desde los orígenes de `ORIGEN_FRONT`; si usas otro puerto, agrégalo ahí. La landing del cliente vive en el repositorio [`fadwa-landing`](https://github.com/cafeteriafadwadev/fadwa-landing). Pasos completos, usuarios de demostración, QR y PIN de mesas: **[runbook de la demo local](docs/runbooks/demo-local.md)**.

### Direcciones de la demo local

| Dirección | Qué es | Quién accede |
|---|---|---|
| `http://127.0.0.1:3002/` | Ingreso del personal | Personal con usuario y clave (gerencia, administración, compras y supervisión además con código 2FA) |
| `/caja`, `/cocina`, `/carta`, `/bodega`, `/efectivo` | Pantallas del personal | Según el rol |
| `http://127.0.0.1:8080/carta.html` | Carta pública y pedido por QR | Público; para pedir exige QR y PIN de la mesa |
| `http://127.0.0.1:8000/salud` | Estado del sistema | Soporte |

La tabla completa, con roles y usuarios, está en el [runbook](docs/runbooks/demo-local.md#mapa-de-direcciones-y-accesos-demo-local).

## Pruebas y evidencia

```bash
python scripts/harness.py --env local     # suite completa; deja evidence/runs/<fecha>_<sha>.json
cd frontend && npm test                   # pruebas del front
python scripts/e2e_carta.py               # E2E en vivo con Chrome visible (demo levantada)
```

- Las pruebas de PostgreSQL necesitan `DATABASE_URL_TEST` apuntando a un servidor **desechable**; sin ella quedan *SKIPPED*, nunca *PASS*.
- Último resultado: **254 PASS, 0 FAIL** en el backend y 64 pruebas en el front. El CI (`.github/workflows/ci.yml`) corre `harness` y `frontend` en cada PR.
- Cada corrida deja evidencia estructurada en [`evidence/`](evidence/README.md).

## Estructura del repositorio

```text
servicio/          API y núcleo de negocio (FastAPI)
  cafeteria/         cuentas, comandas, caja, abastecimiento, precios, carta
  public/            API pública para la web del cliente y QR de mesa
  rutas/             rutas HTTP de acceso, fidelización y apoyo
  migraciones/       47 migraciones SQL (las recientes, con reversión en reversiones/)
  tests/             pruebas de la base
frontend/          front operativo (Next.js): caja, cocina, bodega, efectivo y carta
contracts/         contrato OpenAPI público (versión 0.4.1-qr-opaco)
scripts/           demo local, harness, E2E y utilidades (QR de mesas, código 2FA)
docs/              manual, guías, runbooks, ADR, bitácora y seguridad (ver docs/README.md)
evidence/          resultados de pruebas y capturas de respaldo
specs/             decisiones de Gerencia y especificaciones de trabajo
core/              núcleo reutilizado del hotel de referencia (solo código)
backend/           esqueleto previsto de módulos; hoy el núcleo vive en servicio/
workers/           integraciones y vigilancia de mercado (sin conectores activos)
design-system/     tokens de diseño
database/          reservado: las migraciones vigentes están en servicio/migraciones
tests/             prueba de forma del contrato
```

## API pública

Contrato en [`contracts/public-api.yaml`](contracts/public-api.yaml) (**0.4.1-qr-opaco**, ver [ADR-0019](docs/adr/ADR-0019-api-publica-landing.md) y [ADR-0020](docs/adr/ADR-0020-qr-mesa-firmado-y-pin.md)). Prefijo `/api/v1/public`, con credencial de servicio:

- `GET /catalog`, `/categories`, `/availability`: la última **revisión publicada** de la carta, no la carta operativa (ETag y 304).
- `POST` y `GET /orders`: pedido en el núcleo real, con `Idempotency-Key`. Con mesa, exige el QR firmado y el PIN.

Las pantallas del personal usan rutas internas `/cafeteria/…` con sesión y rol; no forman parte del contrato público.

## Control del proyecto

Estos documentos viven en la raíz y llevan el control de avance:

| Archivo | Para qué sirve |
|---|---|
| [`CHANGELOG.md`](CHANGELOG.md) | Qué cambió en cada versión |
| [`IMPLEMENTATION_STATUS.md`](IMPLEMENTATION_STATUS.md) | Estado de cada requisito |
| [`REQUIREMENTS_TRACEABILITY_MATRIX.csv`](REQUIREMENTS_TRACEABILITY_MATRIX.csv) | Requisito → decisión → prueba → evidencia |
| [`DECISION_LOG.md`](DECISION_LOG.md) | Decisiones técnicas y de Gerencia |
| [`BLOCKERS.md`](BLOCKERS.md) | Lo que está detenido y quién lo desbloquea |
| [`RISK_REGISTER.md`](RISK_REGISTER.md) | Riesgos abiertos |
| [`TEST_PLAN.md`](TEST_PLAN.md) | Plan de pruebas |
| [`EVIDENCE_INDEX.md`](EVIDENCE_INDEX.md) | Índice de evidencia |
| [`REUSE_MATRIX.csv`](REUSE_MATRIX.csv) | Qué se reutiliza del hotel de referencia |
| [`LEARNING_LOG.md`](LEARNING_LOG.md) | Aprendizajes del equipo |
| [`AGENTS.md`](AGENTS.md) | Reglas de trabajo (también para agentes automáticos) |
| [`SECURITY.md`](SECURITY.md) | Política de seguridad |

## Cómo trabajar en este repositorio

- Nunca se empuja a `main`: cada cambio va en una rama propia y entra por pull request, con el CI en verde y revisión humana.
- Un cambio con esquema de base lleva migración **reversible** (`servicio/migraciones/reversiones/`).
- Los secretos y las credenciales viven en `.env` (ignorado por git). `.env.example` solo trae nombres, sin valores.
- Este repositorio **no comparte tablas ni datos con Hotel Herencia**. La referencia de procedencia es el SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, solo para el código tomado. No se cargan precios de producción, DTE ni exportaciones de clientes.
- Simulación no es integración: los adaptadores a sistemas externos (SII, Getnet, Nubox, Previred) siguen simulados hasta tener contrato real.

## Despliegue

Hay configuración de Railway en [`railway.toml`](railway.toml) y [`docs/despliegue-railway.md`](docs/despliegue-railway.md). **Esta versión no se ha desplegado** a staging ni a producción; activarlo requiere activar variables (`PUBLIC_API_TOKEN`, `MESA_QR_SECRET`, etc.) y una decisión explícita de Gerencia (ver [`BLOCKERS.md`](BLOCKERS.md), B-14).

## Licencia

El repositorio es público pero **no declara una licencia**; todos los derechos quedan reservados a su titular mientras no se indique otra cosa.
