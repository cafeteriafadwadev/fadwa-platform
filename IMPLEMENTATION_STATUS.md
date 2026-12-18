# Estado de implementación

Corte: 2026-12-16 (cierre del día), **main** platform `12fc08d` (PR #176, #179, #180, #181) + landing `8324ff2` (PR #33, #34). Bitácora: `docs/bitacora/2026-12-16.md`. Fuente: `REQUIREMENTS_TRACEABILITY_MATRIX.csv` (SDD v1.1 canónica; CR-0002). Origen: `REUSE_MATRIX.csv`. Contrato: OpenAPI **0.3.1-orders-mesa**.

Estados: BACKLOG, READY, IN_PROGRESS, IMPLEMENTED, TESTED, EVIDENCE_REQUIRED, REVIEW_REQUIRED, ACCEPTED, BLOCKED, más SIMULATED, NOT_VERIFIED y RETIRED. Implementado no es aceptado.

| Estado | Requisitos |
|---|---|
| ACCEPTED | ninguno (falta el acta v1.1 de Gerencia). Revisión técnica de los 30 requisitos TESTED hecha por Cristóbal Herrera, responsable de desarrollo, el 2026-12-18 (ver DECISION_LOG, «Revisión técnica 2026-12-18») |
| TESTED (PostgreSQL 16 local, 146 PASS) | RF-001, RF-002, RF-003, RF-004, RF-011, RF-012, RF-013, RF-015, RF-020, RF-021, RF-060 (RBAC por ámbito), RF-061; Incremento 2: RF-022, RF-023, RF-024, RF-025, RF-031, RF-032, RF-033, RF-070 |
| TESTED | RF-010 + RF-050 en **main**: OpenAPI **0.4.1-qr-opaco** (revisión publicada, pedidos, QR de mesa firmado + PIN, ADR-0019 y ADR-0020); harness **242 PASS**; E2E por roles **104/104**; E2E en vivo con Chrome **24/24** (`e2e_vivo_20261216T164305Z.json`). www intacto, staging sin activar. |
| IMPLEMENTED (PR abierto, pruebas en PostgreSQL) | RF-051 (PR #148) |
| PARTIAL | RF-062 (falta VT-06); RF-074 SDD-11 (parcial vía RF-040 + RF-078) |
| SIMULATED | RF-014 (guía simulada hasta VT-02); en memoria en #143 a #146: RF-085 (RF-050 ya no es simulado) |
| NOT_VERIFIED (código de Herencia sin pruebas en Fadwa, PR #147) | RF-034, MFA de RF-060 |
| BLOCKED | RF-041 (VT-03), RF-042 (VT-01), RF-043 (VT-02), RF-044 y RF-045 (VT-04) |
| RETIRED | RF-073 (D-04; no reutilizar) |
| BACKLOG | RF-071 SDD-08; resto |

## Repositorios

| Repo | main | Ramas / PRs activos | CI | Despliegue |
|---|---|---|---|---|
| fadwa-platform | `12fc08d` (#181 mergeado) | #177 RF-076 (otro proceso); #143–#146/#151 no fusionar | CI verde en main post-#176 | sin activar API publica en staging |
| fadwa-landing | `8324ff2` (#34 mergeado) | sin PR propios abiertos | CI verde en main post-#33 | Railway staging: `MENU_SOURCE=legacy`, `ORDERS_ENABLED` off; www/DNS sin tocar |

Dos líneas de trabajo divergentes en platform:

1. #143 → #144 → #145 → #146: servidor con biblioteca estándar y estado en memoria. 67 pruebas PASS (local, 2026-12-02).
2. #147 → #148: servicio FastAPI + PostgreSQL tomado de Herencia `1b8ab6a`. #148: 25/25 PASS en PostgreSQL 16 local (`evidence/runs/20261202T213216Z_ea6181fa_pr148.json`). #147 no trae pruebas propias.

ADR-0001 aceptado el 2026-12-03: consolidar sobre la línea 2 y portar a ella los casos de la línea 1.

## Incremento 1 · núcleo transaccional

- Esquema: `servicio/migraciones/0101_core_estructura.sql y 0102_cafeteria_operacion.sql` (empresas, unidades, sucursales, membresías, insumos, carta versionada, mesas, cuentas, líneas, unidades de consumo, comandas, pagos, guías, salidas, kardex, outbox, auditoría).
- Comandos: `servicio/cafeteria/operacion.py`. Permisos: `servicio/core/permisos.py`. API: `servicio/cafeteria/rutas.py` (`/cafeteria/...`, exige `Idempotency-Key`).
- Invariantes con respaldo en la base: una salida por unidad de consumo (`salida_unica_por_unidad`), una referencia externa por medio y empresa, FK compuestas por empresa y sucursal, kardex, salidas, auditoría y versiones de producto de solo inserción.
- Reverso de pagos: `revertir_pago` (administración y finanzas, con motivo; el pago original no cambia; `reversas_pago` de solo inserción, una por pago). Migración `0103_cafeteria_reversas_pago.sql`.
- Verificación en dos pasos: administración, finanzas y gerencia no operan la API de cafetería sin TOTP activado (403 `segundo_factor_requerido`). Reutiliza el TOTP de Herencia.
- Consultas de pantalla: carta, mesas, cuentas abiertas, detalle de cuenta, pendientes por estación (KDS) y ámbito del usuario (`/cafeteria/yo`).
- Front operacional (`frontend/`, Next.js 16): ingreso con código TOTP, caja (mesas, carta, envío a cocina, cancelación, cobro con vuelto) y cocina/barra (pendientes cada 5 s, Listo, Entregado). Cada acción lleva una clave de idempotencia que se reusa al reintentar. El front no calcula montos. Despliegue: Vercel con `BACKEND_URL` hacia Railway (sin configurar; B-03).
- Demo local con datos sintéticos: `scripts/demo_local.py` (solo PostgreSQL local).
- Pruebas: `servicio/cafeteria/tests/test_operacion.py` (25), `servicio/cafeteria/tests/test_api.py` (3), `frontend/tests` (13, `node --test`). Recorrido manual en navegador el 2026-12-03 (ingreso, mesa, envío, cocina, cobro con vuelto, rechazo por rol): `evidence/capturas/20261203_inc1_caja_mesa_pagada.jpg`.

- Operación sin conexión (RF-062, CP-06.03): la caja guarda en el equipo abrir cuenta, agregar productos y enviar a cocina, con la misma clave de idempotencia del intento original (`frontend/lib/cola.js`). Al volver la conexión envía en orden y sin duplicar; los rechazos quedan visibles como conflictos. Los cobros no se guardan sin conexión. Carta y mesas se muestran desde la última copia conocida. Desde el 2026-12-14 (decisión de Gerencia, ADR-0018) todo lo de la caja funciona sin conexión: cobros, cancelaciones, abrir turno, movimientos y cierre con arqueo también se guardan, con la hora en que se hicieron (cabecera `X-Ocurrido-En`, auditada), y con totales estimados hasta que el servicio confirme. La pantalla abre aunque se recargue sin internet (service worker con el código de las pantallas, sin datos). Ensayo del 2026-12-14 con el servicio y la web apagados: turno abierto con $20.000, Mesa 1 con sándwich y tostadas ($10.100 estimado), cobro de $15.000 en efectivo (vuelto estimado $4.900), retiro de $5.000 y cierre con arqueo de $25.100; al volver se enviaron las 7 acciones sin conflictos, el turno quedó cerrado con diferencia $0 y cada acción con su hora en la auditoría. La recarga de /caja sin servidor abrió con mesas y carta (`evidence/capturas/20261214_inc3_caja_sin_internet_recarga.jpg`). Ensayo en navegador el 2026-12-03 cortando el servidor: Mesa 5 abierta y pedida sin conexión, sincronizada al volver; la cola reenviada dos veces dejó una cuenta y una comanda por estación (`evidence/capturas/20261203_inc1_caja_sin_conexion.jpg`).

Pendiente: respaldo y restauración probada (CP-06.05) y la política de operación sin internet acordada en VT-06 antes del piloto. Apertura y cierre de caja quedan en el Incremento 3.

## Incremento 2 · abastecimiento, lotes y facturas

- Esquema: `servicio/migraciones/0104_cafeteria_abastecimiento.sql` (proveedores, órdenes de compra y líneas, recepciones, lotes con eventos de estado, precios de compra, conteos, ajustes, temperaturas, facturas y diferencias). Las tablas de evidencia son de solo inserción.
- Reglas: `servicio/cafeteria/lotes.py` (fecha límite, costo vigente, consumo FEFO) y `servicio/cafeteria/abastecimiento.py` (comandos con idempotencia, permisos, auditoría y outbox).
- Solo la recepción física conforme sube stock. Lo rechazado no entra; lo dudoso entra como lote en cuarentena y suma recién cuando administración lo libera. Rechazo y cuarentena exigen motivo.
- Cada movimiento de kardex queda ligado a su lote. Venta y baja descuentan por FEFO (primero vence, primero sale); lotes vencidos, en cuarentena o bloqueados no se usan. Si no alcanza, el movimiento queda `sin_lote` y la venta sigue (D-04); la diferencia queda visible.
- Fecha límite = la más restrictiva entre vencimiento del proveedor y plazo interno del insumo, en fecha de Chile.
- Porciones: una unidad de compra con factor (torta = 10 porciones); el saldo del lote se lleva en porciones.
- Conteo: caja y bodega registran diferencias; solo administración aprueba el ajuste, que queda en un informe con costo (NULL si es desconocido).
- Factura (manual o XML DTE): nunca mueve stock; concilia contra lo recibido conforme y deja diferencias de faltante, excedente, precio o insumo sin orden para aprobación.
- Temperaturas: lectura fuera de rango sin acción correctiva queda como excepción abierta y evento.
- Pruebas: `servicio/cafeteria/tests/test_abastecimiento.py` (12, incluye dos consumos simultáneos sobre el mismo lote). Evidencia: `evidence/runs/20261203T184205Z_fecafe0b.json` (69 PASS).

- API (`servicio/cafeteria/rutas_abastecimiento.py`, prefijo `/cafeteria/abastecimiento`): consultas de existencias, proveedores, órdenes, cuarentena, conteos pendientes, lotes, informe de ajustes y diferencias; altas con `Idempotency-Key`; decisiones protegidas por estado (repetir responde 409). El costo de los lotes solo se entrega a administración, finanzas y gerencia. Pruebas: `servicio/cafeteria/tests/test_api_abastecimiento.py` (4).
- Pantalla `/bodega` (`frontend/app/bodega/page.js`): existencias con lotes y avisos de vencimiento, recepción con rechazo y cuarentena, conteo, temperaturas y, para administración, lo que espera aprobación. Validación de formularios en `frontend/lib/bodega.js` (costo vacío = desconocido, nunca cero). Recorrido en navegador el 2026-12-03 con la demo sintética: recepción de leche con 2 en cuarentena, conteo con diferencia y temperatura fuera de rango (`evidence/capturas/20261203_inc2_bodega_recepcion_cuarentena.jpg`). Evidencia: `evidence/runs/20261203T190616Z_a447e7d6.json` (73 PASS).

- Registro sanitario de temperaturas (exigencia de la autoridad sanitaria, pedida por Gerencia el 2026-12-03): toda lectura queda, dentro o fuera de rango, con fecha, hora de Chile, equipo y responsable; no se edita ni se borra (trigger de solo inserción). Un error se corrige con una lectura nueva enlazada y motivo (migración `0105_cafeteria_registro_temperaturas.sql`, una corrección por lectura). Consulta por período, impresión y planilla CSV para fiscalización. Prueba: `test_registro_sanitario_de_temperaturas_completo_inmutable_corregible_y_exportable`. Captura: `evidence/capturas/20261203_inc2_registro_temperaturas_correccion.jpg`.
- Compras y facturas en `/bodega` (administración, gerencia y finanzas): proveedores, órdenes con aprobación, pendiente y cancelación, factura manual y XML del SII. Recorrido el 2026-12-03: orden de pan aprobada, factura con precio distinto sin recepción dejó dos diferencias para aprobar y no movió inventario (`evidence/capturas/20261203_inc2_factura_diferencias.jpg`). Evidencia: `evidence/runs/20261203T214610Z_cc375680.json` (74 PASS).

- Ítems de factura XML: una línea sin insumo queda como diferencia con su ítem; al asociarla en «Por aprobar» se guarda la equivalencia por proveedor (migración `0106`, de solo inserción) y la siguiente factura la reconoce. La conciliación descuenta lo ya facturado por el proveedor y la orden: una entrega en dos facturas no deja diferencia y un cobro repetido aparece como «facturado sin recibir». Evidencia: `evidence/runs/20261203T224541Z_e8363b77.json` (76 PASS), `evidence/capturas/20261203_inc2_xml_item_sin_insumo.jpg`.

- Reclamo al proveedor y nota de crédito (RF-033, ADR-0007): un reclamo nace de una factura con monto y motivo y se cierra solo con la nota de crédito que lo cubre o con desistimiento de Administración con motivo. La nota de crédito (manual o DTE 61 en el XML del SII) rebaja el saldo de la factura que refiere, nunca más que ese saldo, y no mueve inventario. Evidencia: `evidence/runs/20261208T230639Z_64c0e1b0.json` (142 PASS). Migración `0109` reversible y probada. Sección «Facturas y saldo con proveedores» y «Reclamos abiertos» en Compras y facturas. Recorrido el 2026-12-08: factura de $12.000, reclamo de $2.400, nota de crédito de $13.000 bloqueada por superar el saldo y de $2.400 que cerró el reclamo y dejó saldo $9.600 (`evidence/capturas/20261208_inc2_nota_credito_cierra_reclamo.jpg`).

- Solicitud de compra previa a la orden (RF-031, ADR-0008): pestaña «Pedir compra» para bodega, producción y administración; Administración la convierte en orden en borrador o la rechaza con motivo en «Por aprobar». Recorrido el 2026-12-08: bodega pidió 24 de leche y Administración la convirtió en orden (`evidence/capturas/20261208_inc2_solicitud_convertida_en_orden.jpg`).
- Conversión de unidades de la factura (RF-070, ADR-0008): al asociar un ítem del XML se indica cuántas unidades de compra trae una unidad facturada; la conciliación y el precio comparable quedan en la unidad recibida y la línea conserva cantidad, unidad y precio del documento. Migración `0110` reversible y probada. Evidencia: `evidence/runs/20261209T002151Z_fa32d167.json` (146 PASS).
- Compra sugerida por reposición (ADR-0009): mínimo y nivel ideal por insumo y local; la sugerencia sale del saldo del kardex menos lo ya pedido; el administrador del local la valida o cambia y la autoriza. Lo directo al proveedor sale como orden aprobada y lo demás como pedido ya autorizado que recibe el encargado de compras (rol `compras`, sin aprobar). Contabilidad recibe ambos en el mismo momento de la autorización. Migración `0111` reversible y probada.
- Registro de bodega (ADR-0012, reemplazado por ADR-0015): pestaña «Registro de bodega» en `/bodega`; lo recibido se anota solo, cualquier trabajador anota lo que saca, y se ve el saldo y el historial. No descuenta el inventario, porque eso ya lo hace la venta. Migración `0114`. Recorrido el 2026-12-10: llegaron 12 litros de un pedido a compras y la cajera sacó 2 (`evidence/capturas/20261210_inc2_registro_bodega_salida.jpg`).
- Insumo agotado y lista semanal (RF-072, RF-030, ADR-0014): aviso dentro de la aplicación a Administración y compras cuando un insumo llega a su mínimo o a cero; en «Inventario total», la lista de la semana que se prepara los lunes y se descarga para Excel. Migración `0116` reversible y probada. Recorrido el 2026-12-11 (`evidence/capturas/20261211_inc2_lista_semanal.jpg`).
- Inventario por ubicación (requisito INV, ADR-0015): bodega y cocina con saldo propio y el total como suma; recepción a la ubicación de destino; «Bodega y traslados» para anotar lo que se lleva a la cocina (no se puede llevar más de lo que hay, salvo corrección de Administración) y anular con motivo; ventas y mermas desde la cocina; conteos por ubicación; bajas de lo vencido o dañado; lista de los lunes con bodega, cocina, uso semanal y «traer de la bodega»; pestaña «Reportes» con valorización, movimientos, traslados, consumos, mermas, ajustes y diferencias del mes, todo descargable para Excel. Las diez pruebas de aceptación del requisito están en `servicio/cafeteria/tests/test_inventario.py`. Migración `0117` reversible y probada. Evidencia: `evidence/runs/20261212T195630Z_388ac2b3.json` (190 PASS); recorrido el 2026-12-12 (`evidence/capturas/20261212_inc2_traslado_bodega_cocina.jpg`, `evidence/capturas/20261212_inc2_reportes_por_ubicacion.jpg`).

- Correcciones de supervisor (RF-091 / D-02, ADR-0016; antes mal etiquetado RF-071, CR-0002): rol `supervisor` por sucursal; rebaja del importe reconocido de una factura (solo a la baja; la factura y la deuda no cambian) y corrección de lo ya recibido con movimiento compensatorio vinculado. Pestaña «Correcciones» en `/bodega` con historial y planilla para Excel. CP-05.07 en `servicio/cafeteria/tests/test_correcciones.py`. Migración `0118` reversible y probada. Evidencia: `evidence/runs/20261212T202722Z_56131939.json` (197 PASS); recorrido el 2026-12-12 (`evidence/capturas/20261212_inc2_correcciones_supervisor.jpg`).

- Pedido al proveedor directo por su página web o por WhatsApp (RF-076, ADR-0022): en «Compras y facturas» se indica cómo se le pide a cada proveedor; la orden directa trae los botones para abrir su página y copiar la lista, o para abrir WhatsApp con el mensaje escrito. Nada se envía solo y no se guardan claves. Cargar el pedido solo en la página queda para la etapa de integraciones. Migración `0125` reversible y probada. Evidencia: `evidence/runs/20261216T233551Z_53f0dc20.json` (246 PASS). Recorrido el 2026-12-16 (`evidence/capturas/20261216_inc2_pedido_proveedor_botones.jpg`, `..._config.jpg`).
- Encargos de compra versionados (RF-076, D-07, D-08, ADR-0021): una autorización reparte lo pedido en encargos vinculados (órdenes directas a cada proveedor y pedido a Enrique). En «Pedir compra», Administración cambia la cantidad y el proveedor de cada línea sin otra aprobación; cada cambio crea la versión siguiente con su revisión (quién, cuándo, motivo y qué cambió) y avisa a Enrique y a contabilidad. Para el proveedor queda en la bandeja de salida, pendiente del correo de compras (D-11). CP-C01.03 en `servicio/cafeteria/tests/test_encargos.py`. Migración `0123` reversible y probada. Evidencia: `evidence/runs/20261216T230722Z_4aff661c.json` (244 PASS, tras ponerse al día con main); recorrido el 2026-12-14 (`evidence/capturas/20261214_inc2_encargo_versionado_administracion.jpg`, `..._enrique.jpg`).
- Precio pagado contra precio de mercado (RF-075, D-06, ADR-0017): pestaña «Precios» en `/bodega` con el último costo recibido junto a la referencia más baja de Chillán (comercio, producto, fecha y diferencia), historial por insumo, cotizaciones por proveedor y planilla para Excel. Todo sin IVA y por litro, kilo o unidad. CP-C01.02 en `servicio/cafeteria/tests/test_precios.py`. Migración `0119` reversible y probada. Evidencia: `evidence/runs/20261214T183417Z_a7aba7f4.json` (204 PASS); recorrido el 2026-12-13 (`evidence/capturas/20261213_inc2_precios_mercado.jpg`).

Pendiente del Incremento 2: plazos sanitarios definitivos (VT-07, decisión de Gerencia).

## Incremento 3 · caja y custodia (RF-040)

- Esquema: `servicio/migraciones/0108_cafeteria_caja.sql` (turnos de caja y movimientos de solo inserción; un turno cerrado no cambia ni recibe movimientos). Reversión probada en `servicio/migraciones/reversiones/`.
- Dominio: `servicio/cafeteria/caja.py` (apertura con fondo y recepción del turno anterior, ingresos, egresos y retiros con custodio, arqueo por denominación, cierre con cuadratura por medio, resumen del día) y `servicio/cafeteria/asientos_caja.py` (cobros y reversas entran solos a la caja desde el pago confirmado o revertido). Decisiones en ADR-0006.
- API: `servicio/cafeteria/rutas_caja.py`, prefijo `/cafeteria/caja`, cuerpos con esquemas estrictos (dato malo = 422). El pago del núcleo también responde 422 ante un monto que no es entero.
- Permisos: `ver_caja`, `abrir_turno`, `registrar_movimiento_caja`, `cerrar_turno` (caja y administración) y `cerrar_turno_ajeno` (administración). Finanzas, gerencia y auditoría leen.
- Pantalla: pestaña «Turno de caja» dentro de `/caja` (`frontend/app/caja/turno.js`, validación en `frontend/lib/turno.js`), sin nuevo ítem de menú.
- Pruebas: `servicio/cafeteria/tests/test_caja.py` (12, incluye doble apertura simultánea y cobro simultáneo con el cierre), `servicio/cafeteria/tests/test_api_caja.py` (3) y `frontend/tests/turno.test.mjs` (6).

- Cierre diario con reapertura autorizada (ADR-0010): Administración cierra el día cuando no quedan turnos abiertos y se guarda la foto de los totales; con pendientes exige observación. Con el día cerrado no se abre otro turno. Gerencia reabre con motivo y el historial guarda cada cierre y reapertura. Migración `0112` reversible y probada. Recorrido en el navegador: `evidence/capturas/20261209_inc3_dia_*.jpg`.

- Retiros, custodia y depósitos (ADR-0011): cada retiro crea la tarea del encargado de compras y un aviso dentro de la aplicación (botón «Avisos» en la barra, con lo no leído) y en el teléfono aunque la aplicación esté cerrada (Web Push, app instalable; requiere generar `VAPID_PRIVATE_KEY` en el servidor); él confirma lo recibido (diferencia con nota) y registra el depósito en Banco Santander con comprobante, aplicado a uno o más retiros. Pantalla «Efectivo» con la conciliación. Migración `0113` reversible y probada. Capturas: `evidence/capturas/20261209_inc3_efectivo_custodia_deposito.jpg`, `evidence/capturas/20261210_inc3_aviso*.jpg`.
- Cuentas por pagar y pagos a proveedores (RF-034, ADR-0013): pestaña «Pagar a proveedores» en `/bodega`; lo que se debe y lo vencido, pagos que cubren una o varias facturas, anticipos, anulación con motivo y planilla para contabilidad. Migración `0115` reversible y probada. Recorrido el 2026-12-10 (`evidence/capturas/20261210_inc3_pagos_proveedores.jpg`).

Pendiente del Incremento 3: subtotal Getnet por turno (VT-03).
