# Registro de riesgos

| ID | Riesgo | Prob. | Impacto | Mitigación | Estado |
|---|---|---|---|---|---|
| R-01 | Salida de inventario duplicada por reintentos o concurrencia | Media | Alto | Restricción única por empresa, sucursal y unidad de consumo; pruebas concurrentes en PostgreSQL | Abierto |
| R-02 | Cobro duplicado ante respuesta incierta | Media | Alto | Idempotencia por clave; estado pendiente hasta reconsulta (RF-004) | Abierto |
| R-03 | Fuga de datos entre empresas | Baja | Alto | Ámbito derivado en servidor; FK compuestas empresa y sucursal; id ajeno responde como inexistente | Abierto |
| R-04 | Dos líneas de código divergentes en platform | Alta | Medio | ADR-0001 y cierre de los PR superados | Abierto |
| R-05 | Credenciales expuestas en el chat del proyecto (token de GitHub, token de Railway, contraseña) | Alta | Alto | Revocar y rotar; no usarlas en scripts ni registros | Abierto |
| R-06 | Reglas tributarias aplicadas sin VT-01 y VT-02 | Media | Alto | Adaptadores SIMULATED; sin emisión real | Abierto |
| R-07 | Sobreingeniería para una cafetería regional | Media | Medio | Monolito modular; sin colas ni bases extra sin medición | Abierto |
