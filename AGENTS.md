# Instrucciones

- No hacer push a hotelherencia/plataforma-salman-herencia-oficial desde este trabajo.
- No compartir tablas con el hotel. El adaptador de CORE permanece en simulador hasta un contrato real.
- No cargar precios de produccion, DTE, Getnet ni exportaciones de clientes.
- RF-020 conserva sus tres disparadores. No implementar la formula de disponibilidad de DA-04 como si estuviera firmada.
- Una factura no acredita recepcion (RF-032).
- Una recomendacion de inteligencia no cambia precios.
- La adenda v1.2 (RF-086 a RF-090, SDD-20) esta propuesta, no aprobada. El codigo DA-06 esta en colision y no se reutiliza.
- Definition of Done del paquete: PR, migracion reversible si hay esquema, CI, prueba, revision humana. Simulacion no es integracion.
- RF-073 (bloqueo de pedidos por falta de insumos, D-04) fue retirado el 2026-12-02. No implementar bloqueo de pedidos por insumos.
- Las estadisticas de ventas (RF-080) no consideran descuentos ni devoluciones. Caja, contabilidad e inventario si los registran.
- Estado de D-01 a D-14: `specs/decisiones-2026-12-02.md`.
