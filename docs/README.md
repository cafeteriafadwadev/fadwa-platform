# Documentación de Fadwa Platform

Índice ordenado de toda la documentación técnica, operativa y de control del repositorio. Para una visión general con diagramas de arquitectura y flujos, parte por el [README principal](../README.md).

## 1. Operación y uso
| Documento | Qué contiene |
|---|---|
| [manual/Manual-de-usuario-Fadwa.pdf](manual/Manual-de-usuario-Fadwa.pdf) | **Manual de usuario** completo para cliente, cocina, caja, bodega y gerencia ([fuente HTML](manual/Manual-de-usuario-Fadwa.html)) |
| [guia-prueba-manual.html](guia-prueba-manual.html) | Guía corta para validar un pedido completo en 10 pasos |
| [runbooks/demo-local.md](runbooks/demo-local.md) | Cómo levantar la demo local, accesos, roles, QR y pruebas E2E |
| [runbooks/integracion-ecosistema.md](runbooks/integracion-ecosistema.md) | Integración de `fadwa-platform`, `fadwa-landing`, `frontend/` y `sistema_puntos` |
| [runbooks/respaldo-restauracion.md](runbooks/respaldo-restauracion.md) | Procedimiento verificado `pg_dump` → `psql` (RF-062, CP-06.05) |
| [runbooks/operabilidad-integraciones.md](runbooks/operabilidad-integraciones.md) | Gestión de fallos de bandeja de salida y reintentos auditados (RF-063) |
| [despliegue-railway.md](despliegue-railway.md) | Variables de entorno, migraciones y verificación de despliegue en Railway |

## 2. Arquitectura, seguridad y diseño
| Documento | Qué contiene |
|---|---|
| [architecture/README.md](architecture/README.md) | Arquitectura modular por capas, mapa de dominio y reglas invariantes |
| [security/README.md](security/README.md) | Modelo de seguridad, 2FA, QR opaco, rate limit directo IP y alertas |
| [adr/README.md](adr/README.md) | Decisiones de arquitectura (ADR-0019 API pública, ADR-0020 QR opaco y PIN) |
| [diseno/RF-001-perimetro.md](diseno/RF-001-perimetro.md), [diseno/RF-002-aislamiento.md](diseno/RF-002-aislamiento.md), [diseno/RF-001-004-nucleo.md](diseno/RF-001-004-nucleo.md) | Diseño de perímetro, aislamiento multiempresa y núcleo transaccional |
| [diseno/RF-070-fixtures.md](diseno/RF-070-fixtures.md), [diseno/RF-085-gobernanza.md](diseno/RF-085-gobernanza.md) | Fixtures sintéticos de compras/XML y gobernanza de inteligencia/IA |

## 3. Control del proyecto y auditoría
| Documento | Qué contiene |
|---|---|
| [control/BLOCKERS.md](control/BLOCKERS.md) | Bloqueos activos (VT-01..VT-07, permisos, decisiones de Gerencia) |
| [control/RISK_REGISTER.md](control/RISK_REGISTER.md) | Registro de riesgos y mitigaciones vigentes |
| [control/TEST_PLAN.md](control/TEST_PLAN.md) | Plan y cobertura de pruebas (447 backend, 70 frontend, 51 landing, E2E) |
| [control/LEARNING_LOG.md](control/LEARNING_LOG.md) | Aprendizajes operativos y técnicos del equipo |
| [control/REUSE_MATRIX.csv](control/REUSE_MATRIX.csv) | Matriz de reutilización desde el núcleo base |
| [auditoria/PROMPT_EXPERTO_VERIFICACION_SDD.md](auditoria/PROMPT_EXPERTO_VERIFICACION_SDD.md) | Checklist experto de verificación SDD ↔ código ↔ evidencia |
| [bitacora/](bitacora/) y [fase-0/README.md](fase-0/README.md) | Bitácora diaria y diagnóstico histórico de fase 0 |

> En la raíz del repositorio viven solo los archivos canónicos de primer nivel: [`README.md`](../README.md), [`CHANGELOG.md`](../CHANGELOG.md), [`SECURITY.md`](../SECURITY.md), [`AGENTS.md`](../AGENTS.md), [`REQUIREMENTS_TRACEABILITY_MATRIX.csv`](../REQUIREMENTS_TRACEABILITY_MATRIX.csv), [`IMPLEMENTATION_STATUS.md`](../IMPLEMENTATION_STATUS.md), [`DECISION_LOG.md`](../DECISION_LOG.md) y [`EVIDENCE_INDEX.md`](../EVIDENCE_INDEX.md).
