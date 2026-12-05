# ADR-001 — Dos repositorios de aplicación para Fadwa

Estado: propuesto
Fecha: 2026-12-02
Decide: pendiente de Gerencia, Cristóbal y Mikhail (DA-01 y DA-03 siguen abiertas)
Consultados: paquete `Fadwa_SDD_v1.1_2026-12-02`, adenda v1.2 no aprobada, repositorio Herencia SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, sitio `www.cafeteriafadwa.com`

## Contexto

La arquitectura v1.1 propone una aplicación modular y una base relacional para la operación gastronómica, bajo Herencia SpA, sin dar por existente un CORE separado. El encargo de esta fase pide exactamente dos repositorios, `fadwa-landing` y `fadwa-platform`, cada uno con front y backend, y prohíbe clonar el monolito hotelero. El sitio público ya corre en un solo servicio Railway que publica la carta y la administra. Ese servicio no está en el repositorio de Herencia.

## Decisión

Preparar dos aplicaciones. Platform concentra la transacción gastronómica en un monolito modular. Landing es el borde público y no tiene base operacional. El sitio Railway actual sigue vigente hasta un corte aprobado. No se crea un tercer repositorio para tokens ni para el CORE.

## Alternativas consideradas

- Un solo repositorio Fadwa, con front público y operación juntos. Coincide mejor con el Word v1.1 y con el servicio actual. Se descarta como forma de trabajo de esta fase porque el encargo exige el borde separado y porque un despliegue de la carta no debe arrastrar la caja. Volvería a ser la opción correcta si Gerencia firma que la web y la caja se despliegan siempre juntas.
- Clonar `plataforma-salman-herencia-oficial` y borrar el hotel. Se descarta: el esquema, los datos y los despliegues son del hotel, y el README de cafetería no es la operación de Fadwa. Volvería a considerarse solo un módulo concreto, citado por SHA y ruta, dentro de un PR de adaptación.
- Seguir únicamente en el Railway actual y no abrir platform. Se descarta porque ese servicio no tiene POS, inventario ni precio histórico de venta. Volvería a ser suficiente si el alcance se redujera a la carta pública.

## Consecuencias

Hay dos linajes que desplegar y un contrato que mantener. La carta actual y la futura no pueden escribir precios a la vez. Hasta firmar DA-01, esta decisión no autoriza a crear las bases de producción ni a mover DNS. El costo de revertirla, mientras solo existan esqueletos locales, es borrar `repos/` y quedarse con el Railway actual.

## Cumplimiento y verificación

Los esqueletos locales existen y no tienen remoto. La verificación de negocio (precio nuevo en la carta, venta vieja intacta) está descrita en `TEST_PLAN.md` y no está ejecutada.
