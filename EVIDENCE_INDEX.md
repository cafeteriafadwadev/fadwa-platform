# Índice de evidencia

Cada ejecución del harness deja `evidence/runs/<fecha>_<sha>.json`. CI la sube como artefacto `evidencia-<sha>`.

| Fecha UTC | Commit | Ambiente | Alcance | Resultado | Archivo |
|---|---|---|---|---|---|
| 2026-12-10 22:45 | 1e6a3ef + pagos a proveedores (rama inc3/pagos-proveedores) | local, PostgreSQL 16, Python 3.12 | suite completa; frontend 44 PASS y compilación; recorrido en navegador | 173 PASS, 0 FAIL | `evidence/runs/20261211T013616Z_1e6a3ef6.json`; `evidence/capturas/20261210_inc3_pagos_proveedores.jpg` |
| 2026-12-10 21:15 | 9bfa2d5 + registro de bodega (rama inc3/registro-bodega) | local, PostgreSQL 16, Python 3.12 | suite completa; frontend 43 PASS y compilación; recorrido en navegador | 168 PASS, 0 FAIL | `evidence/runs/20261211T000757Z_9bfa2d5c.json`; `evidence/capturas/20261210_inc2_registro_bodega_salida.jpg` |
| 2026-12-10 15:35 | b5c278a + notificación al teléfono (rama inc3/custodia-depositos) | local, PostgreSQL 16 (~/.fadwa-dev), Python 3.12 | suite completa: aviso dentro de la app y Web Push (cifrado RFC 8291 verificado descifrando, firma VAPID verificada, envío una sola vez, solo servicios de push conocidos; sin red). Reemplaza la corrida 20261210T181213Z_7bc0b709 | 163 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261210T183548Z_b5c278a4.json` |
| 2026-12-10 15:33 | ídem | navegador local, datos sintéticos, clave VAPID sintética | manifiesto y service worker servidos; el despachador procesó los 2 avisos; el panel «Avisos en este teléfono» aparece (el navegador de prueba bloquea notificaciones, así que la suscripción real en un teléfono queda para revisión humana) | conforme con limitación | `evidence/capturas/20261210_inc3_avisos_telefono.jpg` |
| 2026-12-10 15:10 | ídem | navegador local, datos sintéticos | compras ve «Avisos (2)» con dos retiros; al abrir uno queda leído, baja a «Avisos (1)» y en Efectivo se ve «aviso a compras: leído» | conforme | `evidence/capturas/20261210_inc3_avisos_en_la_app.jpg`, `evidence/capturas/20261210_inc3_aviso_leido_efectivo.jpg` |
| 2026-12-09 22:16 | 2391733 + custodia y depósitos (rama inc3/custodia-depositos) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con retiros, custodia y depósitos (RF-078, ADR-0011) | 156 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261210T011620Z_2391733f.json` |
| 2026-12-09 22:10 | ídem | navegador local, datos sintéticos | compras recibe dos retiros (uno con diferencia de $1.000 y nota), deposita $49.000 con comprobante; conciliación en cero | conforme | `evidence/capturas/20261209_inc3_efectivo_custodia_deposito.jpg` |
| 2026-12-09 18:59 | 7c75d53 + cierre diario (rama inc3/cierre-diario) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con cierre diario y reapertura autorizada (RF-040, ADR-0010) | 153 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261209T185945Z_7c75d530.json` |
| 2026-12-09 19:00 | ídem | navegador local, datos sintéticos | administra cierra el día con el turno cerrado (ya no se ofrece abrir caja); gerente lo reabre con motivo y el historial muestra ambos | conforme | `evidence/capturas/20261209_inc3_dia_cerrado.jpg`, `evidence/capturas/20261209_inc3_dia_reabierto_por_gerencia.jpg` |
| 2026-12-09 17:58 | 1d3feda + ajuste «el encargado de compras solo recibe» (misma rama) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend: pedido a compras nace autorizado y llega a la vez a contabilidad; el rol `compras` ya no aprueba ni convierte | 149 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261209T175832Z_1d3fedaf.json` |
| 2026-12-09 18:15 | ídem | navegador local, datos sintéticos | administra autoriza leche 8 (vía compras) y pie 2 (directo); compras ve «Leche: 8» en «Pedidos recibidos» sin botones; contabilidad lista ambos con su detalle | conforme | `evidence/capturas/20261209_inc2_pedidos_recibidos_encargado_compras.jpg` |
| 2026-12-09 16:12 | 9fa9e23 + cambios de compra sugerida (rama inc2/solicitud-compra-unidades) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con compra sugerida por reposición, rol encargado de compras y avisos a contabilidad (ADR-0009) | 149 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261209T161249Z_9fa9e237.json` |
| 2026-12-09 16:07 | ídem | local, PostgreSQL 16.2, Python 3.12 | suite completa backend (corrida anterior, descartada) | 148 PASS, 1 FAIL: `test_importacion_productos::test_crear_exige_precio_de_venta` se negó a truncar por otra conexión activa (protección v1-issue-11, el mismo caso ambiental del 2026-12-09 00:16); la corrida siguiente queda en 149 PASS | sin archivo |
| 2026-12-09 16:30 | ídem | navegador local, datos sintéticos | administra configura leche (vía encargado de compras) y pie de limón (directo); la sugerencia propone 6 y 2, se autoriza leche en 8; compras convierte la solicitud y contabilidad ve ambos pedidos | conforme | `evidence/capturas/20261209_inc2_compra_sugerida.jpg`, `evidence/capturas/20261209_inc2_pedidos_informados_contabilidad.jpg` |
| 2026-12-09 00:21 | fa32d16 (rama inc2/solicitud-compra-unidades) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con solicitud de compra y conversión de unidades (RF-031, RF-070) | 146 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261209T002151Z_fa32d167.json` |
| 2026-12-09 00:16 | fa32d16 (misma rama) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend (corrida anterior, descartada) | 145 PASS, 1 FAIL: `test_importacion_productos::test_dos_lineas_nuevas_con_el_mismo_nombre_se_juntan` se negó a truncar por otra conexión activa a la base de prueba (protección v1-issue-11); el archivo solo pasa al repetirlo y la corrida completa siguiente queda en 146 PASS | sin archivo |
| 2026-12-08 23:06 | 64c0e1b (rama inc2/reclamos-notas-credito) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con reclamo y nota de crédito (RF-033) | 142 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261208T230639Z_64c0e1b0.json` |
| 2026-12-05 18:58 | 6adc78f (rama feat/inc3-caja) | local, PostgreSQL 16.15, Python 3.12 | suite completa backend con caja y custodia (Incremento 3) | 136 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261205T185853Z_6adc78f5.json` |
| 2026-12-05 18:58 | 6adc78f | local, Node 24 | front 32 PASS (6 de turno de caja); next build OK; sin recorrido en navegador | conforme | sin captura |
| 2026-12-03 22:45 | e8363b7 (rama inc2/equivalencias-xml) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend | 76 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261203T224541Z_e8363b77.json` |
| 2026-12-03 22:40 | e8363b7 | local, demo sintética | navegador: XML con ítem desconocido → «Asociar» a Leche → segunda factura XML reconocida sola; front 26 PASS | conforme | `evidence/capturas/20261203_inc2_xml_item_sin_insumo.jpg` |
| 2026-12-03 21:46 | cc37568 (rama inc2/temperaturas-compras) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con registro de temperaturas | 74 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261203T214610Z_cc375680.json` |
| 2026-12-03 21:42 | cc37568 | local, demo sintética, Node 24 | navegador: corrección de temperatura con original visible, planilla CSV; administración con dos pasos aprueba orden, libera cuarentena y registra factura con diferencias; front 26 PASS; next build OK | conforme | `evidence/capturas/20261203_inc2_registro_temperaturas_correccion.jpg`, `evidence/capturas/20261203_inc2_factura_diferencias.jpg` |
| 2026-12-03 19:06 | a447e7d (rama inc2/api-bodega) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con API de bodega | 73 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261203T190616Z_a447e7d6.json` |
| 2026-12-03 19:00 | a447e7d | local, demo sintética, Node 24 | pantalla de bodega en navegador: recepción con cuarentena, conteo con diferencia, temperatura fuera de rango; front 24 PASS; next build OK | conforme | `evidence/capturas/20261203_inc2_bodega_recepcion_cuarentena.jpg` |
| 2026-12-03 18:42 | fecafe0 (rama inc2/abastecimiento-lotes) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend con Incremento 2 | 69 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261203T184205Z_fecafe0b.json` |
| 2026-12-03 18:12 | 24609df (rama inc1/pantallas) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend | 57 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261203T181249Z_24609df2.json` |
| 2026-12-03 18:10 | 24609df | local, demo sintética | ensayo sin conexión: corte del servidor, Mesa 5 abierta y pedida, sincronización al volver; cola reenviada dos veces sin duplicados; front 18 PASS | conforme | `evidence/capturas/20261203_inc1_caja_sin_conexion.jpg` |
| 2026-12-03 17:50 | 5a0e89d (rama inc1) | local, PostgreSQL 16.2, Python 3.12 | suite completa backend | 56 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261203T175008Z_5a0e89d5.json` |
| 2026-12-03 17:45 | 5a0e89d (rama inc1) | local, Node 24 | `frontend/tests` (node --test) y `next build` | 13 PASS; build OK | registro manual |
| 2026-12-03 17:40 | 5a0e89d (rama inc1) | local, demo sintética (`scripts/demo_local.py`) | recorrido en navegador: ingreso, mesa, envío, cocina, cobro con vuelto, rechazo por rol | conforme | `evidence/capturas/20261203_inc1_caja_mesa_pagada.jpg` |
| 2026-12-02 21:45 | 9164cd2 (rama inc1) | local, PostgreSQL 16.2, Python 3.12 | suite completa: `tests/` y `servicio/tests` | 52 PASS, 0 FAIL, 0 SKIPPED | `evidence/runs/20261202T214548Z_9164cd2c.json` |
| 2026-12-02 21:32 | ea6181f (PR #148; árbol modificado solo por copiar el harness) | local, PostgreSQL 16.2, Python 3.12 | `servicio/tests` fidelización | 25 PASS, 0 FAIL | `evidence/runs/20261202T213216Z_ea6181fa_pr148.json` |

Ejecuciones sin archivo (registro manual, 2026-12-02, Python 3.14 local):

| Alcance | Resultado |
|---|---|
| platform main `tests/` | 3 PASS |
| platform rama #146 `tests/` | 67 PASS |
| fadwa-landing main `tests/` | 4 PASS |
| Herencia 1b8ab6a `verticales/cafeteria/incremento1` | 19 PASS |
| Herencia 1b8ab6a `core/incremento1` | 13 PASS, 1 FAIL (B-08) |

Prueba de discriminación (2026-12-02, manual): quitando el `FOR UPDATE` de la cuenta, 2 de las 3 pruebas de concurrencia fallan en 3 de 3 ejecuciones; con el bloqueo vuelven a PASS.
