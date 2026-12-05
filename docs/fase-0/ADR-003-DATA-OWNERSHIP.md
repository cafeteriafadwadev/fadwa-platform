# ADR-003 — Propiedad de los datos

Estado: propuesto
Fecha: 2026-12-02
Decide: pendiente de DA-03 y de la decisión de catálogo (en la adenda figura como DA-07; ese código choca con la pauta v1.1 y no se adopta)
Consultados: diseño de arquitectura v1.1, secciones 2 y 7; `GET /api/menu` del 2026-12-02

## Contexto

Hoy el precio que ve el cliente lo escribe la administración de `www.cafeteriafadwa.com`. Herencia posee, en otra base y otro negocio, productos de minibar, caja, facturas de proveedor y concabilidad hotelera. La arquitectura v1.1 reparte dueños: Fadwa la operación gastronómica, Nubox la contabilidad formal, Previred el pago previsional, y el CORE el perímetro societario. Ninguno de esos dueños externos está conectado a Fadwa.

## Decisión

Cuando platform esté aceptada, será la dueña del catálogo operativo, del precio versionado, del pedido, de la receta, del kardex, de la caja de la cafetería y de las recomendaciones de inteligencia. Landing guarda como máximo caché de la proyección pública. Nubox y Previred siguen como sistemas externos, sin copia local que pretenda ser el libro oficial. El servicio Railway actual sigue siendo el dueño operativo del precio publicado hasta el corte. No se cargan sus 138 productos como datos de producción.

La proyección pública omite costo, cantidad, proveedor y datos de clientes. Una venta conserva el precio y la receta de su línea aunque después cambie la carta.

## Alternativas consideradas

- Dejar la carta actual como dueña permanente del precio y hacer que platform la copie. Se descarta porque no versiona ventas ni recetas. Serviría si el alcance no incluyera POS.
- Dos catálogos editables, web y caja. Se descarta: el encargo exige que un precio aprobado llegue a la carta sin otra edición, y dos escrituras no tienen una dueña.
- Usar el stock de Herencia (`0055`) como kardex de Fadwa. Se descarta: es stock hotelero y compartir la tabla está prohibido. El patrón de movimiento sí puede adaptarse en el esquema nuevo.

## Consecuencias

Durante la convivencia hay dos precios posibles si alguien edita la carta vieja y el staging nuevo. La regla operativa hasta el corte es: producción se edita solo en el Railway actual; staging no se publica. Hace falta una persona que coteje la instantánea antes de cualquier importación.

## Cumplimiento y verificación

El OpenAPI propuesto no declara campos de costo ni de cantidad. La prueba de CP-01.03 queda pendiente de implementación. El hash de la instantánea pública está en `AS_IS.md`.
