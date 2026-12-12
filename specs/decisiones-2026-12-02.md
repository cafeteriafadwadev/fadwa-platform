# Decisiones de Gerencia del 2 de diciembre de 2026

Resumen de las respuestas incorporadas al Documento Maestro, al Diseño de Arquitectura y Datos y a las Especificaciones SDD de Ventas e Inventario (versiones "actualizada" del 2 de diciembre de 2026). Los Word siguen siendo la fuente; este archivo no los duplica, solo deja el estado para revisar código contra ellos.

| Acta | Requisito | Estado | Regla acordada |
|---|---|---|---|
| D-01 | RF-032, RF-070 | Aprobado | El stock sube solo con recepción física conforme. La foto de factura precarga líneas para revisión y se avisan los faltantes por línea. |
| D-02 | RF-071 | Aprobado | Solo supervisor corrige a la baja el importe conciliado y modifica cantidades ya registradas. Permiso formal para Ximena, Jocelyn, Ricardo y Linda. Corrección de cantidad = movimiento compensatorio. |
| D-03 | RF-072 | Aprobado | Alerta en el momento en que un insumo se agota antes de la revisión semanal. |
| D-09 | RF-072 | Aprobado (2026-12-11) | Aviso al llegar al mínimo, además del de agotado. Excel a pedido desde la lista de los lunes. |
| D-04 | RF-073 | Retirado | Se elimina el bloqueo de pedidos por falta de insumos. CP-01.05 se retira. El número RF-073 no se reutiliza. |
| D-06 | RF-075 | Aprobado | Localidad Chillán. El listado de compras muestra último precio pagado contra el precio de mercado más bajo y el comercio que lo ofrece. Ver `referencias/precios-mercado-chillan-2026-12-02.csv`. |
| D-07, D-08 | RF-076 | Aprobado | Órdenes generadas en la plataforma. Líneas de Enrique a su perfil; compra directa al proveedor. La cafetería puede cambiar cantidad en unidades y proveedor; quedan versionados y no piden aprobación adicional fuera de la cafetería. Suk, Bidfood y Capricho por confirmar. |
| D-11 | RF-076 | Abierto | Correo de compras por definir. |
| D-12 | RF-078 | Aprobado | El registro del retiro (un clic) crea la tarea en el perfil de Enrique y envía el aviso por WhatsApp antes de que vaya por el efectivo. |
| D-14 | RF-053, RF-080 | Aprobado | Estadísticas por día, semana, mes, hora y tipo, en unidades y dinero, con ranking. Sin descuentos ni devoluciones. |
| D-05, D-10, D-13 | RF-074, RF-077, RF-079 | Sin cambio | Mantienen su estado anterior. |

## Referencias de mercado

El CSV recoge precios web consultados el 2 de diciembre de 2026 en Unimarc, Supermercados Eltit (tienda Chillán), Santa Isabel y Alvi. Hay ofertas temporales de fin de año marcadas como `oferta`. Lider bloqueó la consulta automatizada; ferias, Mercado de Chillán, Suk, Bidfood y Capricho requieren levantamiento o cotización directa. Una referencia de mercado no cambia costos ni precios de venta.

## Numeración

Los Word usan RF-070 a RF-080 y D-01 a D-14. La adenda v1.2 citada en `AGENTS.md` (RF-086 a RF-090, SDD-20) es otro documento y no se renumera aquí.
