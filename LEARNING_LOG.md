# Registro de aprendizaje

| Fecha | Observación | Evidencia | Aprendizaje | Acción |
|---|---|---|---|---|
| 2026-12-02 | Dos líneas de implementación se abrieron en paralelo sin decidir DA-01 | PR #143 a #148 | Sin ADR de motor, el trabajo se duplica | ADR-0001 antes de seguir |
| 2026-12-02 | Los prototipos en memoria pasan todas sus pruebas pero no prueban ACID | 67 PASS en #146 | Un PASS en memoria no acredita RF-003 ni RF-021 | Repetir los casos sobre PostgreSQL |
| 2026-12-02 | El HEAD de Herencia tiene una prueba roja | B-08 | Reutilizar exige correr las pruebas del origen | Registrar SHA y resultado en REUSE_MATRIX |
| 2026-12-02 | Las acciones de empresa pedidas por un usuario de sucursal devolvían 404 | Fallo en `test_permisos_por_rol` | Quien ve la empresa debe recibir 403; solo lo ajeno se oculta como 404 | Corregido en `permisos.py` |
| 2026-12-02 | Bloquear unidad antes que cuenta podía cruzarse con el cobro | Revisión de orden de bloqueos | Un orden único (cuenta y luego unidad) evita interbloqueos | `_unidad_y_cuenta` |
| 2026-12-02 | Sin bloqueo de fila, las pruebas de concurrencia fallan | Mutación manual | Las pruebas discriminan; el PASS no es casual | Mantener la prueba de mutación en el Incremento 7 |
