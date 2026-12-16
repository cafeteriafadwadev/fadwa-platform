# Bloqueos

| ID | Bloqueo | Afecta | Quién desbloquea | Estado |
|---|---|---|---|---|
| B-01 | Sin credenciales de escritura de GitHub en el equipo (git sin credencial guardada, sin `gh`). No se usa el token pegado en el chat. | Push de ramas, PR, GitHub Project | Dueño de la cuenta: `git credential-manager github login` | CERRADO 2026-12-03 (credencial guardada por el usuario) |
| B-02 | `Fadwa_SDD_v1.2_2026-12-02.zip` y `Fadwa_Research_Iteration01_2026-12-02.zip` no están en el equipo. Sin ellos faltan IMP-01 a IMP-16, las fichas SDD-07 a SDD-20 y el inventario de APIs. | Columna `imp` de la matriz; RF-085 a RF-090 | Gerencia | ABIERTO |
| B-03 | Carpeta de Drive de requerimientos sin acceso desde el equipo. Se usan los tres Word "actualizada" del 2026-12-02. | Requerimientos originales | Gerencia | ABIERTO |
| B-04 | `cherrera0001/Agents_Learning_Loops` es privado. | Incremento 6 | Cristóbal | ABIERTO |
| B-05 | `../../fase-0/`, citado en README y specs, no existe en el equipo. | Diagnóstico y ADR previos | Autor de la fase 0 | ABIERTO |
| B-06 | PR #143 a #148 sin revisar ni fusionar; dos líneas divergentes. | Base del Incremento 1 | Cristóbal y Mikhail (ADR-0001) | ABIERTO |
| B-07 | VT-01 a VT-07 abiertas (SII, guía y factura, Getnet, Nubox y Previred, puntos, operación, sanitaria). | RF-014, RF-023, RF-041 a RF-045 y RF-051 en producción | Ver Documento Maestro cap. 9 | ABIERTO |
| B-08 | Herencia `core/incremento1` tiene 1 prueba en FAIL en su HEAD (`test_catalogo_separa_roles_core_y_hotel`: aparece `super_admin`). | Reutilización del catálogo de roles | Equipo Herencia | ABIERTO |
| B-09 | Política de operación sin internet: Gerencia decidió el 2026-12-14 que todo se pueda hacer sin internet, con los permisos de cada rol (ADR-0018). Plazo máximo sin conexión de 72 horas confirmado por Gerencia el 2026-12-14. Faltan los objetivos de recuperación (VT-06). | RF-062 en piloto | Gerencia y responsables de tienda | PARCIAL |
| B-10 | El token oficial (`cafeteriafadwadev`) no tiene el permiso `project`: no se puede editar el tablero Project 2 (Status y Evidence de RF-010 y RF-050 quedaron sin actualizar). | Rastro en GitHub Projects | Cristóbal: `gh auth refresh -s project` con la cuenta oficial | ABIERTO |
| B-11 | La numeración de RF-071 y RF-074 difiere entre el tablero (SDD v1.1) y la matriz de trazabilidad (decisiones D-02 y D-05). | Issues #63 a #66 y #59 a #62; matriz | Gerencia (no renumerar en silencio) | ABIERTO |
| B-12 | Dos procesos (agentes o sesiones) escribieron en los mismos repos el 2026-12-16 (PR #177, guía HTML). | Conflictos y trabajo pisado | Cristóbal: una sola sesión por rama | ABIERTO |
| B-13 | Decisiones de negocio del QR de mesa: sumar un pedido a la cuenta abierta y PIN con display que rote; parámetros de vigencia y bloqueo. | RF-050, ADR-0020 | Gerencia | ABIERTO |
| B-14 | Activar `MENU_SOURCE=platform`, `ORDERS_ENABLED=1`, `PUBLIC_API_TOKEN` y `MESA_QR_SECRET` en staging requiere decisión explícita. | Despliegue de la integración pública | Cristóbal | ABIERTO |
