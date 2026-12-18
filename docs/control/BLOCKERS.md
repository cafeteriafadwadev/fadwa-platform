# Bloqueos vigentes

Corte: 2026-12-18 (`v0.6.2`). Solo se mantienen abiertos los bloqueos que realmente dependen de Gerencia, permisos o terceros.

| ID | Bloqueo | Afecta | Quién desbloquea | Estado |
|---|---|---|---|---|
| B-01 | Credenciales de escritura GitHub | Push de ramas y PR en `fadwa-platform` | Titular del repo | CERRADO (habilitado para `fadwa-platform`; pendiente en `cafeteriafadwadev/fadwa-landing`) |
| B-05 | Documentos de fase 0 fuera del repo | Diagnóstico y ADRs previos | Equipo | CERRADO (PR #188 incorporó `docs/fase-0/`) |
| B-06 | Dos líneas divergentes (#143–#148) | Base del Incremento 1 | Equipo (ADR-0001) | CERRADO (PR #143–#146 cerrados como reemplazados; todo consolidado en `servicio/`) |
| B-07 | Validaciones externas **VT-01 a VT-07** sin credenciales/evidencia real (SII, crédito DTE, Getnet, Nubox/Previred, export real `sistema_puntos`, RTO/RPO piloto, protocolo sanitario) | Paso de modo simulado a real en `RF-014`, `RF-041`–`RF-045`, `RF-051` (migración productiva), `RF-071` | Gerencia, Contabilidad y proveedores externos | ABIERTO |
| B-09 | Objetivos de recuperación (RTO/RPO) para operación sin internet (VT-06; plazo 72h aprobado en ADR-0018 y respaldo/restauración verificado en RF-062) | Piloto productivo | Gerencia | PARCIAL |
| B-10 | Permiso `project` en el token de GitHub para actualizar el tablero Project 2 | Sincronización automática del tablero | Titular de GitHub | ABIERTO |
| B-11 | Conflicto histórico de numeración (`RF-071`/`RF-074`) entre tablero y matriz | Documentación formal | Gerencia | ABIERTO |
| B-13 | Parámetros definitivos de [ADR-0020](../adr/ADR-0020-qr-mesa-firmado-y-pin.md) (vigencia QR, política de cuenta abierta y PIN rotativo en display) | Paso de ADR-0020 de *propuesto* a *aceptado* | Gerencia | ABIERTO |
| B-14 | Decisión de corte productivo (`MENU_SOURCE=platform`, `ORDERS_ENABLED=1`, despliegue de `frontend/` y `fadwa-landing` en Railway y conexión a `www.cafeteriafadwa.com`) | Salida a producción pública | Gerencia / Cristóbal | ABIERTO |
| B-15 | Permiso `push` en `cafeteriafadwadev/fadwa-landing` para `cherrera0001` | Publicación de commits locales `28565c2` y `829727e` (contrato `0.5.0` + variantes) | Titular de `cafeteriafadwadev` | ABIERTO |
| B-16 | Firma del Acta v1.1 de Gerencia y decisión sobre Adenda v1.2 (`RF-087`, `RF-088`, `RF-090`) | Paso de requisitos `TESTED` a `ACCEPTED` y alcance v1.2 | Gerencia | ABIERTO |
