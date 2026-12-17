# Evidencia

Resultados de pruebas y capturas que respaldan lo que dicen los documentos de control. El índice razonado está en [`EVIDENCE_INDEX.md`](../EVIDENCE_INDEX.md).

| Carpeta | Contenido |
|---|---|
| `runs/` | Un JSON por corrida: `<fecha>_<commit>.json` del harness (`python scripts/harness.py`) y `e2e_*.json` de los recorridos de punta a punta. Cada caso lleva commit, ambiente, requisito, resultado esperado y observado |
| `capturas-vivo/` | Capturas del E2E en vivo con Chrome visible (cliente, cocina, caja y otros roles) |
| `capturas-pedido/` | Capturas del pedido público por QR |
| `capturas-carta/` | Capturas de Carta y QR, comprobante, monitor de cocina, celular y la guía |
| `capturas/` | Capturas de pantallas de iteraciones anteriores |

Los datos son de una demo sintética: no hay información de clientes ni credenciales. Un resultado `SKIPPED` nunca cuenta como aprobado.
