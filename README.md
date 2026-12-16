# fadwa-platform

Esqueleto de la operacion de Cafeteria Fadwa. No esta desplegado y no tiene base.

Repositorio: https://github.com/cafeteriafadwadev/fadwa-platform.

No es un clon de Hotel Herencia. La linea de referencia es el SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, solo como procedencia. La especificacion de trabajo es `../docs/sdd/Fadwa_SDD_v1.1_2026-12-02`.

Diagnostico y ADR: `../docs/fase-0/`.

## Limites de este arbol

- Los paquetes de `backend/` estan vacios a proposito. Crear la carpeta no implementa el POS.
- `workers/market-intelligence/` no recolecta nada. Osintgram no esta incluido.
- `contracts/public-api.yaml` es una propuesta 0.0.0, sin servidor.
- No hay semillas de los 138 productos publicados.

## Prueba y evidencia

```text
pip install -r requirements-dev.txt
python scripts/harness.py            # deja evidence/runs/<fecha>_<sha>.json
```

Las pruebas de PostgreSQL necesitan `DATABASE_URL_TEST` (servidor desechable). Sin ella quedan SKIPPED.

## Control del proyecto

Estado: `IMPLEMENTATION_STATUS.md`. Trazabilidad: `REQUIREMENTS_TRACEABILITY_MATRIX.csv`. Reutilización: `REUSE_MATRIX.csv`. Decisiones: `DECISION_LOG.md`. Bloqueos: `BLOCKERS.md`. Riesgos: `RISK_REGISTER.md`. Pruebas: `TEST_PLAN.md`. Evidencia: `EVIDENCE_INDEX.md`. Aprendizaje: `LEARNING_LOG.md`.
