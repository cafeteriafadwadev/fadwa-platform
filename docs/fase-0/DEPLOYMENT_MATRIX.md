# Matriz de despliegue

Fecha: 2026-12-02. Ningún DNS ni proyecto de hosting se modificó.

## Vigente

| Qué | Dónde | Evidencia | Acción de esta fase |
|---|---|---|---|
| Portada, carta, API de menú y administración de carta | Railway, CNAME `www.cafeteriafadwa.com` → `nsqyoaql.up.railway.app` | HTTP 200, cabecera `railway-hikari` | No tocar |
| Ápice `cafeteriafadwa.com` | A `153.52.255.35` | DNS | No tocar. No se comprobó si apunta al mismo servicio |
| Hotel Herencia front | Vercel `plataforma-salman-herencia-oficial` | README del SHA auditado | No tocar |
| Hotel Herencia API | Railway `servicio-production-a2d7.up.railway.app` | README del SHA auditado | No tocar |
| `api.cafeteriafadwa.com` | No existe | DNS NXDOMAIN | No crear todavía |
| `cafefadwa.cl` y subdominios `plataforma` y `api` | No existen | DNS NXDOMAIN | No comprar ni delegar desde aquí. El dominio del encargo queda por confirmar |

## Objetivo, sin crear proyectos todavía

| Aplicación | Proveedor | Raíz | Dominio propuesto | Ambiente |
|---|---|---|---|---|
| Landing front | Vercel | `frontend/` | `www.cafeteriafadwa.com`, solo tras corte aprobado | dev, staging, prod |
| Landing API | Railway | `backend/` | `api.cafeteriafadwa.com` | dev, staging, prod |
| Platform front | Vercel | `frontend/` | `plataforma.cafefadwa.cl`, dominio inexistente | dev, staging, prod |
| Platform API | Railway | `backend/` | `api.cafefadwa.cl`, dominio inexistente | dev, staging, prod |
| Worker FMI | Railway, mismo repo platform | `workers/market-intelligence` | Sin dominio público | cuando haya fuentes autorizadas |

Cada uno con variables propias, healthcheck, logs sin secretos y rollback. Los nombres de proyecto no reutilizan los de Herencia.

## Healthchecks previstos

- Landing API: `GET /health` sin datos de negocio.
- Platform API: `GET /health` de proceso y `GET /readiness` de base, el mismo criterio que `railway.toml` de Herencia (`/readiness`).
- No apuntar esos checks al Railway de la carta actual.

## Corte de la web

Condiciones antes de mover `www.cafeteriafadwa.com`:

1. Dueño del DNS y del proyecto Railway identificados.
2. Staging con la misma revisión de carta que producción, cotejada por una persona.
3. Rollback ensayado: volver el CNAME al servicio actual.
4. La administración de precios tiene un solo sistema de escritura.

Hasta entonces el esqueleto se despliega, si se despliega, en URLs nuevas de preview.
