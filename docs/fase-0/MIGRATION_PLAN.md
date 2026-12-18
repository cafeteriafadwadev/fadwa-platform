# Plan de migración

Estado: plan. No se migró catálogo, precios ni código de producción.

## 1. Código

1. Dejar Herencia en el SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325` como referencia. No se parte una rama allí para Fadwa.
2. Crear los dos repositorios privados cuando haya titularidad de organización.
3. Traer patrones (idempotencia, roles, TOTP, migraciones numeradas) en PR chicos, con la ruta y el SHA de origen en el mensaje. No traer el esquema hotelero.
4. Adaptar `cafeteria_mesas_pos` solo cuando exista el módulo POS y se puedan reexpresar sus 19 casos contra la base. Hoy esas pruebas pasan en memoria y ahí se quedan.

## 2. Carta

1. La evidencia de hoy es `fase-0/evidencia/api-menu-2026-12-02.json`, SHA-256 `dcf32b035eeab6bed04ef73b09f183c47741da7c6818b95406d4a3a8f43313b7`, 138 productos.
2. Esa instantánea no entra como semilla de producción. Sirve para armar, en staging y con datos sintéticos de más, un cotejo: conteo 138 contra el 130 de la adenda, variantes, duplicados de nombre y precios faltantes de alérgeno, receta y costo.
3. Una persona de operación marca cada fila: aceptada, dudosa o rechazada.
4. Solo después de esa marca se importa a una base de staging de platform.
5. La web actual sigue escribiendo y publicando hasta el corte descrito en `DEPLOYMENT_MATRIX.md`.

## 3. Operación que todavía no está en software

POS, inventario, caja, compras y fidelización no tienen un sistema Fadwa localizado en esta auditoría. No hay una base que migrar. El primer incremento es fixtures, no un volcado.

## 4. Identidad de grupo

Usuarios y sociedades del hotel no se copian. El adaptador de CORE permanece en simulador hasta que exista un contrato firmado y un ambiente de prueba del hotel autorizado. Leer la base de producción de Herencia no es el camino de integración.

## 5. Orden de construcción, después de los ADR firmados o explícitamente asumidos

1. Esqueleto, CI, contrato OpenAPI y prueba de que el contrato no contiene campos de costo.
2. Catálogo en staging y publicación de una revisión, todavía sin sustituir la web.
3. Fixtures de venta y de recepción de factura (RF-070) sin documentos reales.
4. Gobernanza de fuentes (RF-085) antes de cualquier conector externo.
5. Pedido QR contra el contrato, en staging.
6. Corte de DNS al final, con rollback ensayado.

## 6. Fuera de esta migración

Getnet, SII, Nubox, Previred, Osintgram y el historial completo de Git de Herencia.
