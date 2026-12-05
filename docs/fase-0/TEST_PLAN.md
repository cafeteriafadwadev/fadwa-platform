# Plan de pruebas

Lo único ejecutado en esta sesión está en la primera tabla. El resto es el plan, no un resultado.

## Ejecutado el 2026-12-02

| Prueba | Resultado |
|---|---|
| `unittest` de `verticales/cafeteria/incremento1/tests` sobre el SHA `1b8ab6a6…` | 19 pruebas, OK. Modelo en memoria. No es Fadwa |
| `GET https://www.cafeteriafadwa.com/` | 200, HTML de portada |
| `GET /carta.html`, `/carta.css`, `/carta.js`, `/api/menu`, `/admin.html`, `/interludio.html` | 200. `/api/menu` con 138 productos y sin campos de costo |
| DNS de los dominios del encargo | Solo existe `cafeteriafadwa.com` / `www`. El resto no resuelve |
| Suite `servicio/tests` de Herencia | No corrida. Exige PostgreSQL. La cifra 566 queda como cita de `estado-v1.md`, no como evidencia nueva |
| Login de administración, pagos, SII, Getnet | No ejecutados |

## Cuando cada repositorio tenga código de negocio

| Tipo | Qué demuestra | Cuándo está de más |
|---|---|---|
| Lint y tipos | El árbol compila | Un esqueleto vacío que solo lista carpetas |
| Unidad | Reglas de precio congelado, idempotencia, aislamiento de sucursal | |
| Integración | Migración reversible contra PostgreSQL de prueba | |
| Contrato | La respuesta pública no tiene costo, stock ni PII; el OpenAPI de platform es el que consume landing | Un YAML sin servidor |
| E2E | Un precio aprobado en platform aparece en la carta de staging y una venta ya hecha conserva el precio anterior | No contra `www` de producción |
| Aislamiento | Un token de mesa no lee otra mesa ni otra sucursal | |
| Concurrencia | Dos cobros no consumen dos veces el mismo saldo. El caso ya existe en memoria como `AT_004` | |
| Idempotencia | Repetir `POST /orders` con la misma clave | |
| Recuperación | Restaurar un respaldo de staging y leer la última revisión publicada | |
| Seguridad | Gitleaks, Semgrep, dependencias. ZAP solo en staging autorizado | No contra el Railway vigente |

## Criterio de la primera prueba de negocio

Tomado de SDD-01, caso CP-01.03, y del encargo: dado un producto publicado, cuando se aprueba un precio nuevo, la carta de esa sucursal muestra la revisión nueva y una línea de venta anterior sigue con el precio y la receta que tenía al cerrarse. Si la publicación falla, sigue la revisión previa.

Esa prueba no se puede dar por hecha con la administración actual: allí un guardado cambia la carta viva y no hay venta histórica que conservar.

## Fixtures

RF-070 y RF-085 se prueban con documentos y fuentes sintéticos. Ningún XML tributario real, ninguna exportación de Getnet y ningún perfil de red social entra al repositorio.
