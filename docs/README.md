# Documentación

Índice de lo que hay en esta carpeta. Para usar la plataforma, empieza por el manual.

## Para usar la plataforma
| Documento | Qué es |
|---|---|
| [manual/Manual-de-usuario-Fadwa.pdf](manual/Manual-de-usuario-Fadwa.pdf) | **Manual de usuario**: cliente, cocina, caja y gerencia, con capturas y diagramas. Fuente: [HTML](manual/Manual-de-usuario-Fadwa.html) y capturas en `manual/img/` |
| [guia-prueba-manual.html](guia-prueba-manual.html) | Guía corta para validar la demo: un pedido de punta a punta en 10 pasos |
| [runbooks/demo-local.md](runbooks/demo-local.md) | Cómo levantar la demo local, direcciones y accesos, pruebas y E2E |
| [runbooks/integracion-ecosistema.md](runbooks/integracion-ecosistema.md) | Cómo integrar `fadwa-platform` con `fadwa-landing`, `sistema_puntos` y el frontend administrativo |
| [runbooks/respaldo-restauracion.md](runbooks/respaldo-restauracion.md) | Procedimiento verificado `pg_dump` → `psql` (RF-062, CP-06.05) |
| [runbooks/operabilidad-integraciones.md](runbooks/operabilidad-integraciones.md) | Operabilidad de fallos de bandeja de salida y reintentos (RF-063) |

## Decisiones y diseño
| Carpeta o archivo | Contenido |
|---|---|
| [adr/](adr/README.md) | Decisiones de arquitectura (ADR): API pública, QR de mesa firmado y PIN |
| [architecture/](architecture/README.md) y [security/](security/README.md) | Referencias de arquitectura y seguridad |
| [RF-001-perimetro.md](RF-001-perimetro.md), [RF-002-aislamiento.md](RF-002-aislamiento.md) | Diseño de perímetro empresarial y de aislamiento entre empresas |
| [despliegue-railway.md](despliegue-railway.md) | Variables y verificación para desplegar en Railway |

## Registro del trabajo y auditoría
| Carpeta o archivo | Contenido |
|---|---|
| [bitacora/](bitacora/) | Qué se hizo cada día, con evidencia, defectos y pendientes |
| [auditoria/PROMPT_EXPERTO_VERIFICACION_SDD.md](auditoria/PROMPT_EXPERTO_VERIFICACION_SDD.md) | Checklist experto para auditar SDD ↔ código ↔ evidencia antes de marcar TESTED/ACCEPTED |
| [fase-0/](fase-0/README.md) | Diagnóstico inicial y plan de la fase 0 |

## Otros documentos del proyecto
El control de avance (estado, trazabilidad, decisiones, bloqueos y riesgos) está en la raíz del repositorio: ver la tabla «Control del proyecto» del [README](../README.md). El resumen de cambios por versión está en [CHANGELOG.md](../CHANGELOG.md).
