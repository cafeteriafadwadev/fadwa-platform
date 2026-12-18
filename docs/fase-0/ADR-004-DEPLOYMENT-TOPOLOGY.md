# ADR-004 — Topología de despliegue

Estado: propuesto
Fecha: 2026-12-02
Decide: pendiente de confirmar propiedad DNS y de DA-01
Consultados: DNS y cabeceras HTTP del 2026-12-02; `railway.toml` y README de Herencia en el SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`

## Contexto

La web de Fadwa ya está en Railway, en un solo servicio, bajo `www.cafeteriafadwa.com`. `api.cafeteriafadwa.com` y todo `cafefadwa.cl` no existen en DNS. Herencia usa Vercel para el front y Railway para el API, con healthcheck `/readiness`. El encargo pide cuatro despliegues nuevos y prohíbe cambiar DNS durante la auditoría.

## Decisión

El objetivo son cuatro despliegues, más un worker en el mismo repositorio platform: front y API de landing, front y API de platform. Se copia el criterio de raíz (`frontend/`, `backend/`) y de readiness, no los proyectos ni las variables de Herencia. No se crea ningún servicio en esta fase. Preview, si más adelante se crea, usa hostnames nuevos. `www` solo cambia de CNAME con dueño identificado, cotejo de carta y rollback ensayado hacia `nsqyoaql.up.railway.app`.

PostgreSQL es la persistencia prevista de platform, sujeta a DA-01. La landing no tiene base de catálogo.

## Alternativas consideradas

- Seguir con un solo Railway para la web y no abrir Vercel. Más simple y más fiel al sitio actual. Se descarta como objetivo porque el encargo separa front y API y porque el servicio actual también contiene la administración. Seguiría siendo correcto para la portada si platform aún no publica carta.
- Poner la API de Fadwa en el proyecto Railway del hotel. Se descarta: mezcla secretos, base y despliegues. No hay condición razonable para reunirlos.
- Inventar los registros DNS de `cafefadwa.cl`. Se descarta: el dominio no resuelve y la propiedad no está verificada.

## Consecuencias

Habrá una factura de hosting más y un periodo con dos webs si el corte se hace mal. El plan de rollback cubre la vuelta del CNAME. Ambientes dev, staging y prod usan variables distintas; prod de platform no se crea hasta tener el cotejo de catálogo.

## Cumplimiento y verificación

Esta sesión solo consultó DNS y HTTP. No hay proyectos Vercel ni Railway nuevos a nombre de Fadwa creados desde aquí. `DEPLOYMENT_MATRIX.md` es la lista vigente.
