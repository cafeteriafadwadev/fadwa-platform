# fadwa-platform

Esqueleto de la operacion de Cafeteria Fadwa. No esta desplegado y no tiene base.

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
