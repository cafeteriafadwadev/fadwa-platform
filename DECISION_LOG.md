# Registro de decisiones

Las decisiones de Gerencia (D-01 a D-14) están en `specs/decisiones-2026-12-02.md`. Aquí van las técnicas (ADR) y los cambios de regla (CR).

## ADR-0001 · Monolito modular FastAPI + PostgreSQL sobre la base de Herencia

- Estado: ACEPTADO por Gerencia el 2026-12-03 (mensaje en el hilo del proyecto). Condición: Hotel y Cafetería comparten la base de Herencia, pero la cafetería se construye en directorios y archivos independientes. Resuelve DA-01.
- Contexto: hay dos líneas en platform (ver `IMPLEMENTATION_STATUS.md`). El prompt maestro prioriza el stack de Herencia (Next.js, FastAPI, PostgreSQL, Vercel, Railway). RF-003, RF-004 y RF-021 exigen transacciones ACID, unicidad y bloqueo que una simulación en memoria no demuestra.
- Decisión: una aplicación FastAPI (`servicio/`) con PostgreSQL 16, migraciones SQL numeradas (`servicio/migracion.py`), idempotencia por empresa y clave (`servicio/idempotencia.py`) y outbox transaccional en la misma base. Sin workers, colas externas ni bases adicionales hasta que una medición lo justifique.
- Consecuencias: #143 a #146 quedan como fuente de casos y reglas (ADAPT), no como runtime. Estructura: `servicio/core/` (empresas, sucursales, membresías, permisos, outbox, auditoría; sin reglas de vertical) y `servicio/cafeteria/` (operación, API `/cafeteria`, pruebas). Migraciones separadas por archivo: `0101_core_estructura.sql` y `0102_cafeteria_operacion.sql`. Lo del hotel no se copia a este repositorio.
- Costo: una base PostgreSQL y un servicio web en Railway; sin licencias.

## ADR-0002 · Harness con evidencia estructurada

- Estado: ACEPTADO técnicamente en el Incremento 0.
- `scripts/harness.py` ejecuta pytest y guarda por caso commit, ambiente, fecha, requisito, esperado, observado, duración y hallazgo en `evidence/runs/*.json`. CI levanta PostgreSQL 16 y sube la evidencia como artefacto. Las pruebas que necesitan base quedan SKIPPED sin `DATABASE_URL`, nunca PASS.
- Nota: las ramas #143 a #146 quitaron el workflow con el motivo de validar en local. Se restituye porque el Documento Maestro (cap. 10) exige integración continua para aceptar. Si Actions no está disponible para la cuenta, se registra en `BLOCKERS.md`.

## CR-0001 · Separar stock físico, comprometido, disponible y reconocido

- Estado: NO SOLICITADO. El prompt maestro pide distinguirlos; RF-020 excluye reservas obligatorias y D-04 retiró el bloqueo de pedidos por insumos (RF-073). El Incremento 1 solo registra el stock reconocido en kardex y muestra cuentas abiertas como información, sin comprometer stock. Cualquier compromiso exige un CR aprobado por Gerencia.


## CR-0002 · Numeración canónica RF-071 / RF-074 (y serie D-xx)

- Estado: APLICADO el 2026-12-16. Fuente canónica: SDD v1.1 + Project 2 / `docs/fase-0/` (no la serie D-xx de la matriz local).
- Problema: la matriz de platform reutilizó RF-070–RF-080 para decisiones D-01–D-14 con significados distintos a los del SDD. En concreto, RF-071 en matriz era «ajustes de supervisor (D-02)» y RF-074 era «descongelación por porción (D-05)», mientras el tablero y el SDD dicen caducidad/aptitud (SDD-08) y custodia/depósitos (SDD-11).
- Decisión:
  1. **RF-071** = Caducidad, descongelación y aptitud (SDD-08). D-05 queda como propuesta bajo este RF.
  2. **RF-074** = Custodia y depósitos de efectivo (SDD-11). Cobertura parcial en código: RF-040 + RF-078.
  3. **D-02** (ajustes de supervisor, ADR-0016, CP-05.07) se etiqueta **RF-091** en la matriz. Evidencia histórica que diga «RF-071» + D-02 sigue válida; el ID canónico hacia adelante es RF-091.
- Consecuencias: issues #37 y #40, Project 2 y `REQUIREMENTS_TRACEABILITY_MATRIX.csv` alineados. Otras colisiones D-xx vs SDD-14 (RF-075…RF-080) quedan documentadas en la columna `nota` de la matriz; no se renumeran en bloque hasta acta.
- Costo: nulo en runtime; solo trazabilidad.

## ADR-0003 · Concurrencia e idempotencia del núcleo

- Estado: PROPUESTO con el Incremento 1.
- Cada comando corre en una transacción: bloquea la cuenta con `SELECT ... FOR UPDATE` y luego la unidad con `FOR NO KEY UPDATE` (orden fijo). La versión de la cuenta permite detectar cambios concurrentes (`version_esperada`).
- La autorización se evalúa antes de consultar la clave de idempotencia, para que una clave conocida no devuelva datos a quien no tiene ámbito.
- Unicidad en la base, no solo en código: salida por unidad, pago por referencia externa, guía por folio, evento de outbox por agregado.
- Tablas de evidencia (kardex, salidas, auditoría, versiones de producto) rechazan UPDATE y DELETE por trigger. Una corrección es un movimiento compensatorio.

## ADR-0004 · Lotes, FEFO y excepción sin lote

- Estado: PROPUESTO con el Incremento 2.
- El saldo de un lote es la suma de sus movimientos de kardex; no hay columna de saldo que pueda desalinearse. Todo movimiento nuevo lleva lote o queda marcado `sin_lote` (restricción `kardex_lote_o_excepcion`, NOT VALID para no reescribir historia previa).
- El estado del lote (disponible, cuarentena, bloqueado) es el último evento de `lote_eventos`, de solo inserción.
- Consumo FEFO con bloqueo de los lotes del insumo en orden fijo (`ORDER BY id FOR UPDATE`): dos ventas simultáneas no reparten el mismo saldo.
- Falta de lote no bloquea la venta (D-04, RF-073 retirado): el faltante se registra `sin_lote` al costo vigente, o NULL si es desconocido (nunca cero).
- La factura no mueve kardex; solo la recepción conforme o la liberación de cuarentena lo hacen, una vez por lote (índice único por lote y causa).
- La fecha de negocio se calcula en Python con zona America/Santiago (`tzdata`), no con la zona del servidor de base de datos.

## ADR-0005 · Registro sanitario de temperaturas inmutable con correcciones enlazadas

- Estado: PROPUESTO. Origen: Gerencia, 2026-12-03 («el ministerio de salud así lo exige»).
- Toda lectura se guarda, también las que están en rango. La tabla rechaza UPDATE y DELETE.
- Una corrección es otra lectura con `corrige_a` y motivo obligatorio; cada lectura se corrige una vez y la cadena queda visible. La alerta de una lectura fuera de rango se cierra al corregirla o al registrar acción correctiva.
- La consulta y la planilla usan fecha y hora de Chile y entregan el dato original junto a su corrección y responsable.
- Pendiente de validar con la autoridad o asesor sanitario: frecuencia mínima de registro por equipo, rangos por tipo de alimento y tiempo de conservación del registro (VT-07).
- Gerencia (2026-12-14): se proponen rangos por tipo de alimento a partir de la carta y del DS 977/96 (`specs/referencias/temperaturas-por-tipo-2026-12-14.md`). Al anotar, se elige el tipo y el rango se llena solo; Gerencia los confirmó «por el momento» el mismo día; si cambian, se edita una sola tabla (`TIPOS_TEMPERATURA`). Cada lectura sigue guardando su propio mínimo y máximo.

## ADR-0006 · Caja por turno adaptada de Herencia, con el vínculo al pago en el movimiento

- Estado: PROPUESTO con el Incremento 3 (RF-040, SDD-02, CP-02.03; custodia de SDD-11).
- Se reutiliza el modelo de caja del hotel (Herencia `0050_caja_y_contabilidad`, `servicio/contabilidad.py`): turno único por caja, fondo inicial, arqueo por denominación, cuadratura por medio, justificación mínima de 10 caracteres, entrega al turno siguiente y cobros con la caja cerrada absorbidos por el turno que se abre después.
- Diferencias deliberadas con Herencia:
  - Todo va por empresa y sucursal con FK compuestas y el ámbito de las membresías; un turno ajeno responde como inexistente.
  - La tabla `pagos` no se altera: el vínculo pago→turno vive en `caja_movimientos` (índice único por pago y por reversa). Así el núcleo de cobro del Incremento 1 queda intacto y un pago no entra dos veces a la caja.
  - Los movimientos llevan signo y el efectivo esperado es fondo + suma de movimientos en efectivo; no hay columna de saldo que se desalinee.
  - El retiro registra custodio emisor (usuario) y receptor (persona que recibe el efectivo) y publica `RetiroEfectivoRegistrado` en la bandeja de salida. El aviso por WhatsApp de D-12 será un consumidor de ese evento (RF-078), no parte de este cambio.
- Un cobro confirmado sin turno abierto no se bloquea: queda sin turno y es visible en la pestaña Turno y en el resumen del día. Exigir turno abierto para cobrar en efectivo es una política que debe decidir Gerencia (en Herencia es un parámetro).
- Una caja por sucursal para los cobros (`principal`). El esquema admite varias cajas por sucursal; repartir cobros entre cajas queda para cuando el local lo pida.
- Lectura del turno abierto con `FOR SHARE` al asentar un cobro y `FOR UPDATE` al cerrar: un cobro simultáneo con el cierre queda en el cierre o en el turno siguiente, nunca en ambos (prueba concurrente).
- La tolerancia desde la que un cierre queda para revisión se lee de `ajustes_plataforma` (`caja_tolerancia_revision_clp`, 0 por defecto), no del código. Las denominaciones son las de curso legal en Chile.
- Reversión: `servicio/migraciones/reversiones/0108_cafeteria_caja.sql`, probada (revertir y volver a aplicar).
- Pendiente del Incremento 3: cierre diario definitivo con reapertura autorizada y rastro, conciliación del subtotal Getnet por turno (VT-03) y depósitos con aplicaciones (SDD-11, RF-074 canónico; pieza RF-078).

## ADR-0007 · Reclamo al proveedor y nota de crédito sin movimiento de inventario

- Estado: PROPUESTO con el Incremento 2 (RF-033). No reutiliza `servicio/notas_credito_proveedor.py` de Herencia porque opera sobre las tablas del hotel (`documentos_proveedor`, `core_stock_bodega`, `cuentas_por_pagar`); la cafetería no comparte tablas con el hotel (AGENTS.md).
- Un reclamo nace de una factura de compra, con monto entero en pesos y motivo, y puede citar la diferencia de conciliación que lo motiva (una diferencia se reclama una sola vez). Queda abierto hasta que una o más notas de crédito lo cubren (pasa a `acreditado`) o Administración desiste con motivo (`desistido`). Un reclamo cerrado no cambia (trigger).
- La nota de crédito (DTE 61) refiere una factura registrada del mismo proveedor y nunca supera su saldo (total menos notas anteriores). Si la factura tiene un único reclamo abierto, la nota lo cubre sin que haya que elegirlo. Es de solo inserción y su folio no se repite por proveedor.
- No mueve inventario: lo que se devuelve ya salió (o nunca entró) por el rechazo o la cuarentena de la recepción, igual que la factura nunca acredita recepción (RF-032, D-01).
- Un total de factura desconocido deja el saldo desconocido: no se toma como cero ni limita la nota; un monto de nota desconocido se rechaza.
- El XML del SII acepta ahora el tipo 61 junto a 33 y 34 y lo enlaza por la referencia (`FolioRef`) a la factura.
- Permisos: `reclamar_proveedor` (administración y finanzas), `ver_compras` (además gerencia y auditoría), desistir con `aprobar_diferencia` (administración).
- Pendiente: pagos al proveedor y cuentas por pagar (Incremento 3, finanzas).
- Reversión: `servicio/migraciones/reversiones/0109_cafeteria_reclamos_notas_credito.sql`, probada.

## ADR-0008 · Solicitud de compra que ordena sin bloquear, y factor de unidad por ítem del proveedor

- Estado: PROPUESTO con el Incremento 2 (RF-031, RF-070).
- Solicitud de compra: bodega, producción o administración piden insumos por sucursal. Administración la convierte en una orden en borrador (elige proveedor, puede ajustar cantidades y precios) o la rechaza con motivo. La solicitud resuelta no cambia (trigger) y la orden guarda de qué solicitud nació. Crear una orden sin solicitud sigue permitido: la solicitud ordena el pedido, no lo bloquea (coherente con el retiro de RF-073).
- Conversión de unidades: el proveedor factura en su unidad (caja, saco) y la bodega recibe en la unidad de compra de la orden. Al asociar un ítem del XML a un insumo se indica cuántas unidades de compra trae una unidad facturada (factor, 1 por defecto, nunca cero). La conciliación y el último precio comparable (RF-025) usan la cantidad y el precio convertidos; la línea de factura conserva cantidad, unidad y precio del documento para auditoría.
- Cambiar el factor de un ítem es una equivalencia nueva (la tabla es de solo inserción): rige para las facturas siguientes y el historial muestra quién lo cambió.
- Reversión: `servicio/migraciones/reversiones/0110_cafeteria_solicitud_compra_unidades.sql`, probada.

## ADR-0009 · Compra sugerida por reposición y dos caminos de pedido

- Estado: PROPUESTO con el Incremento 2 (RF-031, RF-020), a pedido de Gerencia del 2026-12-09.
- Por sucursal e insumo, Administración o Gerencia configuran mínimo, nivel ideal (unidad del insumo), cuánto trae una unidad de compra, el camino y el proveedor habitual.
- La sugerencia se calcula, no se guarda: saldo del kardex (lo que llegó menos lo que se usó) sin lo vencido; si queda en el mínimo o bajo él, sugiere lo que falta para el nivel ideal, descontando órdenes abiertas no recibidas y solicitudes pendientes, en unidades de compra redondeadas hacia arriba. Solo sugiere: no bloquea ventas ni pedidos (RF-073 retirado).
- El administrador del local valida, cambia o pone en cero cada cantidad y autoriza: esa autorización es la aprobación. Camino «directo» (pastelería: Suk, Bidfood y otros): una orden aprobada por proveedor, con aviso `pedido_directo_autorizado` a contabilidad. Camino «compras» (verduras, congelados y otros): un pedido que nace `autorizada` y llega al encargado de compras y a contabilidad a la vez (aviso `pedido_compras_autorizado`). Se guarda lo sugerido junto a lo autorizado.
- Rol nuevo `compras` (encargado de compras, Enrique): solo recibe los pedidos autorizados en «Pedidos recibidos» para comprarlos; no aprueba ni convierte (corrección de Gerencia del 2026-12-09). Usa segundo factor. Finanzas, Administración, Gerencia y Auditoría ven los pedidos directos y los pedidos a compras, con su detalle, en «Pedidos informados a contabilidad». El envío real del aviso (correo o WhatsApp) queda para el adaptador de notificaciones; hoy queda en la bandeja de salida.
- Reversión: `servicio/migraciones/reversiones/0111_cafeteria_reposicion_sugerida.sql`, probada (exige quitar antes las membresías `compras`).

## ADR-0010 · Cierre diario de caja con reapertura autorizada e historial de solo inserción

- Estado: PROPUESTO con el Incremento 3 (RF-040, SDD-02, CP-02.03).
- Cada cierre y cada reapertura de un día de una sucursal es una fila nueva en `caja_dias` (solo inserción, versiones que alternan cierre/reapertura). El estado del día es la última fila; nada se sobrescribe.
- Cerrar el día (Administración, permiso `cerrar_dia`) exige que no quede ningún turno abierto de la sucursal y guarda la foto de los totales del día. Si el día no tuvo turnos, hay turnos en revisión, cobros sin turno o cuentas con saldo, exige una observación de al menos 10 caracteres y deja la lista de pendientes en la foto.
- Con el día cerrado no se abre otro turno con esa fecha (servicio y trigger en la base). Los cobros siguen permitidos: un cobro con la caja cerrada lo absorbe el turno siguiente, como antes (ADR-0006).
- Reabrir (Gerencia, permiso `reabrir_dia`) exige motivo de al menos 10 caracteres. Quien cierra no es quien reabre: separación de funciones. Un nuevo cierre deja su propia foto; el historial muestra todas.
- Eventos `DiaCajaCerrado` y `DiaCajaReabierto` en la bandeja de salida, uno por versión.
- Revisión humana: confirmar que el cierre lo hace Administración y la reapertura Gerencia.
- Reversión: `servicio/migraciones/reversiones/0112_cafeteria_cierre_diario.sql`, probada.

## ADR-0011 · Retiros con aviso dentro de la aplicación, custodia del efectivo y depósitos conciliados

- Estado: PROPUESTO con el Incremento 3 (RF-078 / D-12, RF-040, SDD-11).
- Cada retiro de caja es una tarea para el encargado de compras (rol `compras`): aparece «por recoger» en la pantalla Efectivo y, en la misma transacción, queda un aviso dentro de la aplicación en `notificaciones`, dirigido al rol `compras` (y a la sucursal).
- Cambio de Gerencia (2026-12-10): el aviso NO va por WhatsApp, sino dentro de la aplicación. Se descartó el envío por WhatsApp Business Platform antes de fusionar; no hay plantilla de Meta, claves ni teléfonos en la configuración, ni llamadas a servicios externos.
- El usuario ve sus avisos en el botón «Avisos (n)» de la barra superior, que se actualiza cada minuto. Al abrir uno queda marcado como leído (`notificacion_lecturas`, por usuario, solo inserción) y lleva a la pantalla Efectivo. Solo lo ven usuarios con el rol destinatario dentro de su ámbito; los enlaces de un aviso son siempre internos.
- Notificación en el teléfono aunque la aplicación esté cerrada (Gerencia, 2026-12-10): la aplicación es instalable (manifiesto e íconos de Fadwa) y usa Web Push, el estándar de los navegadores, sin proveedor contratado. Cada usuario activa «Avisos en este teléfono»; la suscripción queda en `push_suscripciones`. Un despachador en segundo plano envía cada aviso nuevo una sola vez (`notificacion_push`, solo inserción), cifrado para cada teléfono (RFC 8291) y firmado con las claves VAPID del servidor (RFC 8292, `VAPID_PRIVATE_KEY`, solo en el servidor). Solo se llama a servicios de push conocidos (Google, Apple, Mozilla, Microsoft); un teléfono dado de baja (404/410) se borra. Android: Chrome, con o sin instalar. iPhone: iOS 16.4 o superior y solo con la aplicación agregada a la pantalla de inicio desde Safari. Sin la clave VAPID el canal queda apagado y el aviso sigue dentro de la aplicación.
- Destino fijo (Gerencia, 2026-12-10): el efectivo siempre se deposita en Banco Santander, cuenta de Cafetería Fadwa. El aviso lo dice y la pantalla de depósito propone ese banco.
- El encargado confirma lo que recibió. Si no cuadra con lo retirado, exige nota de al menos 10 caracteres; la diferencia queda visible en la conciliación, no se esconde.
- El depósito bancario se registra con fecha (no futura), banco y comprobante (único por banco) y se aplica a uno o más retiros ya recibidos, sin pasar lo que cada uno tiene en custodia. El monto del depósito es la suma de lo aplicado.
- Conciliación por retiro: retirado, recibido, depositado y en custodia; totales por recoger, en custodia, depositado y diferencias.
- Todo es de solo inserción; una corrección es un registro nuevo.
- Permisos: `custodiar_efectivo` (compras y administración), `ver_custodia` (además finanzas, gerencia y auditoría). La caja no ve la custodia.
- Revisión humana: confirmar que el encargado de compras es quien recoge y deposita.
- Reversión: `servicio/migraciones/reversiones/0113_cafeteria_custodia_depositos.sql` (antes que la de 0108), probada.

## ADR-0012 · Registro de bodega: ingresos y salidas, aparte del inventario

- Estado: REEMPLAZADO por ADR-0015 (2026-12-11). Gerencia aclaró que la bodega es una ubicación con saldo propio dentro del inventario (requisito INV) y no un registro aparte. La tabla `bodega_movimientos` queda solo como historial.
- La bodega guarda los insumos envasados; no frutas, verduras ni masa de fajitas. Reutiliza el catálogo de insumos, con una marca por insumo (`se_guarda_en_bodega`, editable por Administración y Gerencia; todo nace marcado y hay que desmarcar lo que no va).
- Sacar de bodega NO descuenta el inventario (kardex): el consumo ya se descuenta al vender, según la receta. Hacerlo también al sacar lo descontaría dos veces. Por eso es un registro aparte, de solo inserción (`bodega_movimientos`).
- Ingreso: se anota solo al registrar la recepción, por lo conforme; lo que estaba en cuarentena, al liberarse. Al recibir se puede elegir el pedido hecho al encargado de compras: queda cerrado (`pedidos_compras_recibidos`), sale de su bandeja y deja de contar como «ya pedido». Si trajo menos, la compra sugerida vuelve a pedir la diferencia.
- Salida: la anota cualquier trabajador (caja, producción, bodega, administración y compras), en envases o en la unidad del insumo. No hay devoluciones. Nunca se rechaza por falta de saldo: si queda negativo, se avisa.
- Corrección: bodega o administración anotan lo que realmente hay (conteo con motivo); sirve también de carga inicial. No toca el inventario.
- Revisión humana: confirmar qué insumos no se guardan en bodega.
- Reversión: `servicio/migraciones/reversiones/0114_cafeteria_registro_bodega.sql`, probada (antes que la de 0110).

## ADR-0013 · Cuentas por pagar y pagos a proveedores

- Estado: PROPUESTO con el Incremento 3 (RF-034).
- Lo que se debe por una factura no se guarda: es su total menos las notas de crédito y menos los pagos aplicados y no anulados. Un total desconocido deja la deuda desconocida y avisada, nunca en cero.
- Un pago puede cubrir varias facturas del mismo proveedor, por completo o en parte (abono). Lo que no cubre ninguna factura es un anticipo, que se aplica después. No se puede aplicar a una factura más de lo que se debe, ni repetir un comprobante vigente del mismo proveedor y medio.
- Todo es de solo inserción: un pago mal anotado se anula con motivo de al menos 10 caracteres y lo que cubría vuelve a deberse.
- El sistema solo registra pagos ya hechos: no transfiere dinero ni mueve la caja. Si el efectivo salió de una caja, el egreso se anota aparte en el turno.
- Excepciones visibles: vencida, sin vencimiento, sin total, con reclamo o diferencias abiertas, y saldo a favor (nota de crédito llegada después del pago). Ninguna impide pagar, salvo la falta de total.
- Planilla para contabilidad (CSV) con facturas, notas de crédito y pagos del período.
- No reutiliza `cuentas_por_pagar` ni `cxp_movimientos` de Herencia: son tablas del hotel.
- Permisos: `pagar_proveedores` (finanzas y administración); gerencia y auditoría ven. Revisión humana: confirmar quién anota los pagos.
- Reversión: `servicio/migraciones/reversiones/0115_cafeteria_pagos_proveedores.sql`, probada.

## ADR-0014 · Aviso de insumo agotado y lista de compras semanal

- Estado: PROPUESTO con el Incremento 2 (RF-072 / D-03, RF-030, CP-03.04, CP-C01.01).
- Gerencia (2026-12-11): la lista sale del inventario total de todos los insumos, que incluye lo de bodega, y se muestra ahí; el registro de bodega es interno y no interviene. Se prepara los lunes. D-09 cerrado: también se avisa al llegar al mínimo.
- Aviso de agotado: cuando un consumo (venta, entrega, merma o ajuste) deja un insumo en cero, sin contar lo vencido, se avisa dentro de la aplicación a Administración y al encargado de compras. Lo mismo al llegar a su mínimo configurado. Solo al cruzar: no se repite hasta que vuelva a subir. No bloquea ventas (RF-073 retirado).
- Límite conocido: un lote que pasa a vencido de un día para otro no genera aviso; se ve como agotado en existencias y en la lista.
- Lista semanal: lo agotado, lo que está en su mínimo y lo que llegará a él al cerrar las cuentas abiertas. Lo entregado ya se descontó, así que no se cuenta dos veces. Administración la prepara una vez por semana, los lunes, con la caja de los días anteriores cerrada; si el lunes se pasa, se puede preparar después en la misma semana; queda guardada y no cambia. Es informativa: se pide desde la compra sugerida (ADR-0009).
- La planilla para Excel se descarga a pedido.
- Reversión: `servicio/migraciones/reversiones/0116_cafeteria_lista_semanal.sql`, probada.
- Ajustado por ADR-0015: la lista suma bodega y cocina, muestra cada una, considera lo que se usa en una semana y separa lo que hay que traer de la bodega de lo que hay que comprar.

## ADR-0015 · Inventario por ubicación: bodega y cocina, traslados y consolidado (INV)

- Estado: PROPUESTO con el Incremento 2, a pedido de Gerencia del 2026-12-11 (requisito INV, obligatorio en V1.0). El Diseño de Arquitectura y Datos ya definía el lote «por insumo, ubicación y recepción».
- Ubicaciones por local (`ubicaciones`): nacen dos, Bodega (almacén) y Cocina (operativa), y se pueden agregar más sin cambiar la lógica. La principal de cada tipo recibe las compras o descuenta las ventas.
- Cada movimiento del kardex tiene ubicación. El saldo de una ubicación es la suma de sus movimientos; el consolidado, la suma de todas. Lo registrado antes de la migración 0117 queda en la cocina; el primer conteo de bodega lo separa.
- Recepción: lo conforme entra solo a la ubicación de destino indicada; sin indicarla, a la bodega o, si el insumo no se guarda ahí (frutas, verduras, masa de fajitas), a la cocina. La cuarentena liberada entra donde se recibió.
- Traslado (`traslados_inventario`): producto, cantidad, origen, destino, fecha, usuario y nota; genera dos movimientos del mismo lote (sale y entra) y no cambia el total. Cualquier trabajador anota bodega → cocina; al revés, o por sobre lo disponible, solo Administración, como corrección con motivo de al menos 10 caracteres. Lo vencido o bloqueado no se traslada. Un traslado mal anotado se anula con el contrario, con motivo; ambos quedan.
- Consumos: venta ordinaria al pagar, cuenta virtual al entregar y crédito al emitir la guía descuentan de la cocina, una sola vez (RF-020, RF-021). Si se vendió antes de anotar el traslado, la venta no se bloquea (RF-073 retirado): la cocina queda negativa a la vista y, al anotarlo, lo vendido se imputa a los lotes que llegaron (`regularizacion`, suma cero).
- Bajas (`bajas_inventario`): Administración descarta lo vencido o dañado desde la ubicación donde estaba; queda como merma y no como venta.
- Conteos por ubicación; la diferencia avisa a Administración, que aprueba o rechaza el ajuste. Informe mensual de diferencias con valor (último precio de compra; desconocido no vale cero).
- Lista y compra sugerida: usan el consolidado sin lo vencido ni lo bloqueado y estiman lo que se usa en una semana (ventas de las últimas cuatro). Si falta en la cocina y hay en la bodega, recomiendan traerlo y no comprarlo; se puede fijar un mínimo para la cocina. Aviso «Trae de bodega» a Administración y bodega.
- Reportes con planilla para Excel: inventario por ubicación y consolidado con valorización, movimientos con el saldo después de cada uno (ingresos, traslados, consumos, mermas, ajustes) y diferencias del mes.
- Permisos: `trasladar_inventario` (caja, producción, bodega, administración, compras), `corregir_traslado` y `dar_de_baja` (administración). Se retiran `sacar_de_bodega` y `contar_bodega`.
- Revisión humana: confirmar el primer conteo de bodega y cocina al empezar, y qué insumos entran a la bodega.
- Reversión: `servicio/migraciones/reversiones/0117_cafeteria_inventario_por_ubicacion.sql`, probada (conserva el total por insumo).

## ADR-0016 · Correcciones de supervisor: importe reconocido y cantidades recibidas

- Estado: PROPUESTO (RF-091 / D-02, CP-05.07; decisión de Gerencia del 2026-12-02). Antes se citaba como RF-071 por error de numeración; ver CR-0002.
- Nuevo rol `supervisor`, asignado por sucursal (o para toda la empresa) en `membresias`; con segundo factor, como los demás roles privilegiados. Gerencia lo formaliza para Ximena, Jocelyn, Ricardo y Linda; administración no lo tiene por defecto.
- Importe reconocido: el supervisor rebaja lo que la cafetería reconoce de una factura en la conciliación interna. Solo a la baja, en pesos enteros, nunca bajo cero y nunca sobre una factura sin total (un importe desconocido no se corrige). Cada rebaja parte de la anterior (`correcciones_importe`, solo inserción).
- La factura y la deuda con el proveedor no cambian: siguen el documento tributario menos notas de crédito y pagos (ADR-0013). La diferencia se gestiona con el proveedor (reclamo y nota de crédito, RF-033). Gerencia (2026-12-13): el reclamo se hace a mano; al rebajar, el sistema avisa a contabilidad (finanzas) y a Administración, y en «Pagar a proveedores» la factura queda marcada con la diferencia por reclamar hasta que una nota de crédito la cubra.
- Cantidad recibida: el supervisor cambia lo recibido conforme de una línea de recepción (en unidades de compra), hacia arriba o hacia abajo. Queda la corrección (`correcciones_recepcion`, solo inserción) y un movimiento compensatorio vinculado en el kardex (causa `correccion`); el movimiento original no se edita.
  - Al subir, entra al mismo lote y en la misma ubicación de la recepción.
  - Al bajar, sale del mismo lote donde esté. Si ya se usó, lo que falta queda sin lote en la ubicación de la recepción, como una venta sin saldo: no se bloquea nada (RF-073 retirado) y el conteo lo aclara.
  - La conciliación con facturas, lo pendiente de una orden y lo ya pedido usan la cantidad corregida.
- Cada corrección registra motivo (al menos 10 letras), valor anterior y nuevo, usuario y fecha, en su tabla y en la auditoría. Pestaña «Correcciones» en `/bodega`, con reporte del día y del mes de cada corrección (quién, cuándo, antes, después y motivo) y planilla para Excel (Gerencia, 2026-12-13); administración, finanzas, gerencia y auditoría ven el historial (`ver_correcciones`).
- Una factura sin orden pertenece a las sucursales que recibieron de ese proveedor: ahí puede corregirla un supervisor de sucursal.
- Reversión: `servicio/migraciones/reversiones/0118_cafeteria_correcciones_supervisor.sql`, probada (los movimientos compensatorios quedan como ajustes; el saldo no cambia).

## ADR-0017 · Precio pagado contra precio de mercado y cotizaciones

- Estado: PROPUESTO (RF-075, D-06, CP-C01.02; decisión de Gerencia del 2026-12-02).
- Cada sucursal tiene una localidad (`sucursales.localidad`, Chillán al empezar). La comparación usa solo referencias de esa localidad; una de otra localidad no cuenta.
- Tres cosas separadas: lo pagado (`precios_compra` de recepciones, por unidad del insumo y neto), las referencias de mercado (`precios_mercado`) y las cotizaciones de proveedores (`cotizaciones_proveedor`). Las dos últimas son de solo inserción y nunca cambian costos, inventario ni precios de venta.
- Normalización: cada referencia guarda el precio, lo que trae en la unidad del insumo (1 L = 1000 ml) y si incluye IVA (19 %). Se compara el neto por unidad; en pantalla se muestra por litro, kilo o unidad.
- Por comercio vale su consulta más reciente; el «más bajo» es el menor neto entre comercios. Se muestran comercio, producto, tipo de precio (normal, oferta o mayorista), fecha de consulta y la diferencia con lo pagado, en pesos y porcentaje.
- Las cotizaciones de un mismo proveedor se comparan entre sí con la unidad normalizada (variación contra la anterior).
- Lo pagado de facturas no entra en la comparación porque el precio de factura va por unidad de compra, no por unidad del insumo.
- Permisos: ven `administracion`, `finanzas`, `gerencia`, `auditoria` y `compras` (`ver_precios`). Anotan precios de comercio `administracion`, `gerencia` y `compras`. Anotan cotizaciones `administracion` y `compras`.
- Carga inicial: el estudio de mercado de `specs/referencias/precios-mercado-chillan-2026-12-02.csv` (Unimarc, Eltit, Santa Isabel y Alvi) se importa sin duplicar. Lo que no se puede llevar a la unidad del insumo se informa y no se carga.
- Gerencia (2026-12-14): los precios de mercado se actualizan cada vez que se va a comprar. La consulta es manual. Como las compras se preparan cada semana (lista del lunes), una referencia consultada antes del lunes de la semana queda marcada «Actualizar antes de comprar» en «Precios» y en la lista de compras, que también muestra el precio más bajo de Chillán junto a cada insumo por comprar. Suk, Bidfood y Capricho se agregan cuando entreguen cotización.
- Reversión: `servicio/migraciones/reversiones/0119_cafeteria_precios_mercado.sql`, probada.

## ADR-0018 · Caja completa sin internet

- Estado: PROPUESTO (RF-062, CP-06.03, B-09; decisión de Gerencia del 2026-12-14: «la idea es que todo pueda hacerse sin internet»).
- Todo lo de la caja se puede hacer sin conexión: abrir cuenta, agregar productos, enviar a cocina, cobrar (efectivo, tarjeta o transferencia), cancelar productos, abrir turno, registrar ingresos, egresos y retiros, y cerrar turno con arqueo. Cada acción queda guardada en el equipo (`frontend/lib/cola.js`) con la misma clave de idempotencia del intento y la hora en que se hizo, y se envía en orden al volver la conexión. Reenviar la cola completa no duplica nada.
- La hora en que se hizo viaja en la cabecera `X-Ocurrido-En` (ISO 8601 con zona). El servicio la guarda en la auditoría de la acción (`sin_conexion`, `ocurrido_en`) junto a la hora real de llegada, y la usa como fecha de negocio al abrir turno, para que un turno abierto sin internet quede en su día. Solo acepta horas de hasta 72 horas atrás y no más de 5 minutos adelante; fuera de eso responde 422 y la acción queda como conflicto visible para revisión (`servicio/cafeteria/sin_conexion.py`).
- Sin conexión, lo que se ve es una estimación: el total de la cuenta con los últimos precios conocidos de la carta, el vuelto, y lo que debería haber en la caja. Un producto sin precio conocido deja el total desconocido, nunca en cero; entonces hay que escribir el monto recibido. Los montos, el vuelto y el cuadre de verdad los calcula el servicio al recibir las acciones, y las diferencias quedan en el cierre como siempre.
- Lo que el servicio rechaza al llegar (por ejemplo, una cuenta que otra caja ya cerró) no se pierde: queda en «Por revisar» con su motivo, junto con lo que dependía de ello. Con la sesión vencida, la cola espera a que alguien vuelva a ingresar.
- La pantalla de caja abre aunque se recargue sin internet: el service worker guarda el código y los estilos de las pantallas (nunca datos del sistema ni respuestas de `/api`), y la pantalla usa la última copia de usuario, sucursal, carta, mesas, cuentas y turno guardada en el equipo.
- Plazo máximo sin conexión: 72 horas, confirmado por Gerencia el 2026-12-14. Pendiente: los objetivos de recuperación (VT-06). Las autorizaciones siguen siendo las de cada rol: sin internet nadie puede hacer algo que con internet no podría, porque el servicio vuelve a revisar los permisos al recibir cada acción.
- Sin cambios de esquema: no hay migración.

## ADR-0019 · API pública de lectura y pedidos para el borde landing

- Estado: PROPUESTO, implementado en main (TESTED, sin ACCEPTED). Detalle y cumplido vs pendiente en `docs/adr/ADR-0019-api-publica-landing.md`.
- Decisión: platform es dueña de `/api/v1/public` (catálogo por revisión publicada inmutable, disponibilidad y pedidos en el núcleo real). Landing solo consume, con credencial de servicio, y no guarda precios ni pedidos. `publicar_producto` sigue siendo operativo; lo público sale solo con `publicar_catalogo_publico`.
- Consecuencias: contrato versionado (hoy 0.4.0), copia fijada y fixtures reales en landing, `MENU_SOURCE=legacy` y `ORDERS_ENABLED` apagados por defecto.

## ADR-0020 · QR de mesa firmado y PIN de presencia

- Estado: PROPUESTO, implementado en main (TESTED, sin ACCEPTED). Detalle en `docs/adr/ADR-0020-qr-mesa-firmado-y-pin.md`.
- Decisión: la mesa solo entra con un token firmado (HMAC, caducidad, época rotable) más un PIN de 4 dígitos; 5 fallos bloquean la mesa 10 min; una mesa con cuenta abierta no recibe otra por QR; caja, administración y gerencia cierran el canal. El id de mesa en claro deja de existir. Delivery es un canal aparte.
- Pendiente de Gerencia: parámetros (vigencia, bloqueo), sumar pedidos QR a la cuenta abierta y PIN con display que rote.

## ADR-0021 · Encargos de compra versionados y perfil de Enrique

- Estado: PROPUESTO (RF-076, D-07, D-08, CP-C01.03; decisión de Gerencia del 2026-12-02). D-11 (correo de compras) sigue abierto: el correo de Enrique queda en blanco hasta que Gerencia lo entregue (2026-12-14).
- Una autorización del administrador del local reparte lo pedido en encargos vinculados (`autorizacion_id`): una orden directa por proveedor y un pedido al encargado de compras, que lo ve en su perfil («Pedidos recibidos»).
- Desde la cafetería, con el permiso `revisar_encargo` (Administración del local), se cambia la cantidad y el proveedor de cada línea mientras el encargo no empieza a llegar. No pide otra aprobación. Agregar o quitar insumos, o cambiar precios, sigue el flujo vigente (un pedido nuevo).
- Las líneas autorizadas no se editan: cada cambio crea la versión siguiente del encargo, que reemplaza a la anterior, y deja una revisión de solo inserción (`encargo_revisiones`: quién, cuándo, motivo y qué cambió). Una línea que cambia de proveedor pasa a la versión siguiente del encargo vigente de ese proveedor en la misma autorización, o a uno nuevo. Si un encargo queda sin líneas, la orden se cancela con el motivo. Al pasar a otro proveedor, el precio pactado no se copia.
- La versión reemplazada ya no se puede recibir ni volver a cambiar; cambiar una versión exige su número (`version_esperada`), y el reintento con la misma clave no duplica nada.
- Aviso al destinatario: Enrique recibe un aviso en la plataforma (y al teléfono, si lo activó) con lo que cambió; contabilidad (finanzas) también. Para el proveedor queda el evento `orden_revisada` en la bandeja de salida, marcado «pendiente: correo de compras por definir (D-11)»: el envío por correo es una integración futura.
- Reversión: `servicio/migraciones/reversiones/0123_cafeteria_encargos_versionados.sql`, probada.

## ADR-0022 · Pedido al proveedor directo por su página web o por WhatsApp

- Estado: PROPUESTO (RF-076; indicación de Gerencia del 2026-12-16). Lo que no compra el encargado de compras se pide en la página web de cada proveedor, con el perfil que la cafetería tiene creado allí (Bidfood, Mi Dark), o por WhatsApp (Kreams, Catanambú, Suk, Myl Cookies, Capricho).
- Cada proveedor guarda su canal de pedido (`web` o `whatsapp`) y su destino: la página (solo `https://`) o el número con el código del país. La migración `0125` lo exige con restricciones.
- En «Pedidos autorizados por llegar», la orden directa muestra «Abrir página del proveedor» y «Copiar lista», o «Pedir por WhatsApp», que abre el chat con el mensaje del pedido ya escrito (`wa.me`). Una persona revisa y envía: la plataforma no envía nada por su cuenta.
- No se guardan claves de esos perfiles. El número es un dato del proveedor que se anota en la pantalla, no va en el repositorio, y la auditoría registra solo que hay número.
- Cargar el pedido solo en la página del proveedor queda pendiente: depende de que cada proveedor ofrezca una conexión para sistemas externos. Se revisará en la etapa de integraciones; no se simula.
- Reversión: `servicio/migraciones/reversiones/0125_cafeteria_proveedor_canal_pedido.sql`, probada.

## Revisión técnica 2026-12-18 · requisitos TESTED

- Estado: REGISTRADA. Responsable: Cristóbal Herrera, responsable de desarrollo (indicado por él en el hilo del proyecto el 2026-12-18).
- Alcance: los 30 requisitos con estado TESTED en `REQUIREMENTS_TRACEABILITY_MATRIX.csv` (RF-001 a RF-004, RF-010 a RF-013, RF-015, RF-020 a RF-025, RF-030 a RF-034, RF-040, RF-050, RF-060, RF-061, RF-070, RF-072, RF-075, RF-078, RF-091 e INV). Cada fila lleva el sello en la columna `nota`.
- Qué cubre: revisión técnica de código, pruebas y evidencia versionada. **No es la aceptación**: ningún requisito pasa a ACCEPTED hasta el acta v1.1 de Gerencia.
- Consecuencias: se cierran las tareas «Evidencia y revisión humana» de los requisitos TESTED que las tienen; los issues padre siguen abiertos hasta el acta.

## RF-071 · Descongelación por porciones (SDD-08, CA-08.01)

- Estado: IMPLEMENTADA en simulación. No define plazos sanitarios: el plazo interno lo indica quien descongela y el modo `real` exige `PROTOCOLO_DESCONGELACION_APROBADO=1` (VT-07, decisión de Gerencia).
- Descongelar no crea stock: el kardex no cambia; el lote reparte su saldo entre porciones congeladas y asignadas (`descongelaciones`). La condición de guardado es un historial aparte (`lote_condiciones`) porque `lotes` es de solo inserción.
- La baja de lo vencido se hace con la baja de inventario existente; aquí solo se marca la porción como `descartada` con motivo.
- Reversión: `servicio/migraciones/reversiones/0126_descongelacion.sql`, probada.

## RF-063 · Operabilidad de integraciones (SDD-19, CA-19.08)

- Estado: IMPLEMENTADO en simulación (sin integraciones reales todavía; simulación no acredita proveedor real).
- Un fallo del consumidor no detiene a los demás eventos. Se guarda ámbito, operación, intentos y la clase del error; **nunca** la carga del evento ni el mensaje del error. Al tercer intento el evento queda `en_revision` y sale un aviso a administración y gerencia.
- Reintentar es una acción auditada de administración o gerencia; un reintento que funciona deja el fallo `recuperado` y el efecto ocurre una vez.
- Pendiente: un proceso residente que invoque `procesar_con_alertas` por integración real, cuando exista contrato.
- Reversión: `servicio/migraciones/reversiones/0127_fallos_integracion.sql`.

## Corte v0.6.0 (2026-12-18) · Completitud SDD v1.1 y frontend administrativo `/gestion`

- Estado: TESTED en `dev` (401 PASS backend en `evidence/runs/20261218T154805Z_78438ca6.json`, 69 PASS frontend, 50 PASS landing). Ningún requisito pasa a ACCEPTED hasta la firma del Acta v1.1 de Gerencia.
- Alcance incorporado sobre PostgreSQL con migraciones reversibles probadas (`0128` a `0136`):
  - `0128`: RF-005 Financiamiento empresarial (SDD-18, simulación interna).
  - `0129`–`0132`: RF-081 Simulación de precios, RF-082 Promociones y merma, RF-083 Experimentación comercial y RF-084 Memoria y aprendizaje (SDD-14).
  - `0133`: RF-073 Ciclo de vida del catálogo y discontinuación (SDD-10; archivo lógico y reactivación; D-04 bloqueo por insumos permanece RETIRED).
  - `0134`: RF-076..RF-080 y RF-085 Inteligencia de mercado y gobernanza de fuentes e IA (SDD-14; segregación, dedup, cuotas, prompt injection como dato, vista POS solo lectura).
  - `0135`: RF-074 Conciliación bancaria segregada de depósitos de efectivo (SDD-11 CA-11.01).
  - `0136`: RF-051 Ledger de fidelización, canjes concurrentes sin sobregiro, opt-out y ensayo de migración reconciliada (SDD-13 CA-13.01).
  - Sin esquema adicional: RF-075/RF-053 Inteligencia comercial interna (SDD-12) y estadísticas D-14; RF-062 respaldo/restauración verificada `pg_dump`/`psql` (`servicio/cafeteria/respaldo.py`); RF-052 enrutamiento público multisucursal (`?branch=`).
- Frontend operativo/administrativo: nueva vista `/gestion` y ampliación de `/efectivo`, `/bodega` y `/carta` con 46/46 rutas front↔back verificadas.
- Permanecen abiertos únicamente los 22 issues bloqueados por integraciones externas (`VT-01`..`VT-04`: SII, Getnet, Nubox, Previred) y los 3 issues de la Adenda v1.2 no aprobada (`RF-087`, `RF-088`, `RF-090`).

## Corte 2026-12-18 · integraciones externas en simulación y modelo de ramas

- RF-041 (Getnet, VT-03), RF-042 (documento de venta, VT-01), RF-014 y RF-043 (crédito y documentación, VT-02), RF-044 (Nubox, VT-04) y RF-045 (Previred, VT-04) quedan implementados **solo en simulación** (migraciones `0138` a `0141`, reversibles y probadas). Todo documento o archivo es sintético, marcado `simulado` y sin validez tributaria o legal; el modo real se rechaza por configuración (`GETNET_REAL_HABILITADO`, `EMISION_DTE_REAL_APROBADA`, `EMISION_CREDITO_REAL_APROBADA`, `NUBOX_INTEGRACION_APROBADA`, `PREVIRED_INTEGRACION_APROBADA`) y aun con ellas no hay integración conectada. **Simulación no acredita integración real**: cada VT sigue abierta hasta tener su evidencia externa.
- RF-087, RF-088 y RF-090 (adenda v1.2 no aprobada) no se implementan.
- Modelo de ramas decidido por Cristóbal Herrera: solo `dev`, `qa` y `main` (producción). No hay ramas de feature. Lo que no se llevó a producción (servidor HTTP en memoria, copias del sitio público) queda en las etiquetas `archivo/linea-en-memoria-servidor-api` y `archivo/fase-0-evidencia-publica`.
- Verificación: harness local 447 PASS, E2E público y por roles (104/104). Evidencia: `evidence/runs/20261218T171725Z_0948ae3d.json`.

## Corte 2026-12-18 · OSINTgram experimental para seguimiento comercial

- Decisión de Cristóbal Herrera: el método `osintgram_experimental` (RF-077) puede ejecutarse **solo** para seguimiento comercial de tiendas y fuentes abiertas, nunca perfiles personales ni seguimiento de individuos.
- Condiciones: `OSINTGRAM_EXPERIMENTAL_HABILITADO=1` y `HIKERAPI_KEY` en el entorno; fuente aprobada por una persona distinta de quien la registra, con licencia de uso comercial y vigente; URL HTTPS pública (anti-SSRF); proveedor HikerAPI (cabecera `x-access-key`).
- Solo se guardan métricas de la publicación (texto, enlace, interacciones, fecha). Ubicaciones y listas de personas se descartan. La deduplicación, el 429 diferido, la suspensión en 401/403 y el aislamiento del POS no cambian.
- Esto matiza RF-085/CA-14.10, que prohibía la ejecución automática. Pendiente: confirmación de Gerencia en el acta. Prueba: `test_sincronizar_api_oficial_bloquea_osintgram_y_maneja_200_429_403`.
- Fuente abierta `web_publica` (migración `0142`, reversible): páginas comerciales abiertas (carta, promociones, catálogo) por HTTPS, respetando robots.txt; extrae líneas con precio y oferta, sin datos de personas. Misma gobernanza (aprobación por otra persona, licencia comercial, cuotas, deduplicación).
- Descubrimiento abierto (`POST /cafeteria/mercado/descubrir`): busca competidores y otras tiendas por categoría y zona en OpenStreetMap (Overpass, ODbL), sin límite de país ni región (la zona es texto libre). Registra negocios con nombre comercial y su sitio web como fuente `web_publica` pendiente de aprobación humana; no lee ni guarda teléfonos, correos ni personas.

