# Registro de aprendizaje

| Fecha | Observación | Evidencia | Aprendizaje | Acción |
|---|---|---|---|---|
| 2026-12-02 | Dos líneas de implementación se abrieron en paralelo sin decidir DA-01 | PR #143 a #148 | Sin ADR de motor, el trabajo se duplica | ADR-0001 antes de seguir |
| 2026-12-02 | Los prototipos en memoria pasan todas sus pruebas pero no prueban ACID | 67 PASS en #146 | Un PASS en memoria no acredita RF-003 ni RF-021 | Repetir los casos sobre PostgreSQL |
| 2026-12-02 | El HEAD de Herencia tiene una prueba roja | B-08 | Reutilizar exige correr las pruebas del origen | Registrar SHA y resultado en REUSE_MATRIX |
| 2026-12-02 | Las acciones de empresa pedidas por un usuario de sucursal devolvían 404 | Fallo en `test_permisos_por_rol` | Quien ve la empresa debe recibir 403; solo lo ajeno se oculta como 404 | Corregido en `permisos.py` |
| 2026-12-02 | Bloquear unidad antes que cuenta podía cruzarse con el cobro | Revisión de orden de bloqueos | Un orden único (cuenta y luego unidad) evita interbloqueos | `_unidad_y_cuenta` |
| 2026-12-02 | Sin bloqueo de fila, las pruebas de concurrencia fallan | Mutación manual | Las pruebas discriminan; el PASS no es casual | Mantener la prueba de mutación en el Incremento 7 |
| 2026-12-16 | CI no ejecutaba las pruebas de la API pública | pytest.ini sin `servicio/public/tests`; PR #176 decía "4 passed" solo de correrlas a mano | Un PASS manual no es evidencia de CI: el `testpaths` debe incluir cada paquete nuevo | Se agregó la ruta; revisar `testpaths` al crear paquetes |
| 2026-12-16 | Fixtures de contrato escritos a mano pueden no parecerse a la respuesta real | Regeneración desde un platform real destapó la forma verdadera de los 409/422 | El contrato fijado se captura de un servidor real | `scripts/regenerar_contrato_landing.py` |
| 2026-12-16 | El E2E contra procesos reales encuentra lo que las pruebas unitarias no | 404 de recurso, login que no navegaba, clave React duplicada, 409 en vez de 404 | Cada flujo nuevo necesita un E2E con navegador real además de pruebas de servicio | `scripts/e2e_roles.py`, `e2e_vivo.py` |
| 2026-12-16 | `next dev` (v16) bloquea 127.0.0.1 y el front no hidrata | Login enviado como GET (`/?`); log "Blocked cross-origin request" | Un formulario React sin hidratar falla en silencio | `allowedDevOrigins` en `next.config.mjs`; reiniciar el front tras cambiar de rama |
| 2026-12-16 | El id de mesa en la URL era falsificable | Cualquiera podía escribir `?mesa=M7` | Presencia = algo que se firma (token) y algo que solo se ve en la mesa (PIN) | ADR-0020 |
| 2026-12-16 | Con autocrlf, git muestra cientos de archivos modificados que son solo fin de línea | `git diff --ignore-cr-at-eol` daba 0 diferencias reales | Medir antes de forzar un checkout; hacer `git add` solo de archivos propios | Usar `--ignore-cr-at-eol` para contar cambios reales |
| 2026-12-16 | Filas CSV con comas sin comillas rompen la matriz de trazabilidad | RF-010, RF-040, RF-050, RF-060, RF-078 con 15 o 16 columnas | Escribir CSV con `csv.writer`, no a mano | Comprobar que todas las filas tienen 13 columnas |
| 2026-12-16 | Dos procesos escribiendo en los mismos repos se pisan | Otro proceso restyló el HTML de la guía y abrió #177 mientras se trabajaba | Una sola sesión por rama; verificar `git status` antes de editar un archivo compartido | Ver BLOCKERS B-12 |
