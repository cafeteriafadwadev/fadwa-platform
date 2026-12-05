# ADR-002 — Integración con el CORE de Herencia

Estado: propuesto
Fecha: 2026-12-02
Decide: pendiente de DA-03
Consultados: `docs/arquitectura/estado-v1.md` y `AGENTS.md` del SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`; sección 7 del diseño de arquitectura Fadwa v1.1

## Contexto

Fadwa pertenece al Grupo Salman. La arquitectura v1.1 asigna al CORE la identidad, la sociedad, la unidad, la sucursal y los contratos compartidos de compras y finanzas. En el SHA auditado ese CORE no es un servicio: la V1 operable es el hotel, y `core/README.md` dice que el núcleo documental no está implementado. La identidad que sí funciona vive en `servicio/` del hotel. El encargo prohíbe modificar ese repositorio, su base y sus despliegues, y prohíbe compartir tablas.

## Decisión

Fadwa no crea un segundo maestro de sociedades ni copia usuarios del hotel. Platform incluye un adaptador `integrations` con dos implementaciones: una contra un contrato que todavía no existe, y un simulador de datos sintéticos para desarrollo. Mientras el simulador esté activo, la documentación y el health de integración dicen `simulado`. No se llama a la API de producción de Herencia.

## Alternativas consideradas

- Leer las tablas del hotel. Se descarta por el encargo y porque acopla el ciclo de Fadwa al esquema hotelero. Volvería a verse solo con un contrato de solo lectura, una vista estable y autorización del propietario del hotel.
- Dar por integrado el CORE porque existen `specs/000-core` y módulos de contabilidad en `servicio/`. Se descarta: la spec de cafetería está BLOCKED y esos módulos son del hotel. Volvería a ser válido un puerto concreto cuando tenga pruebas de contrato en un ambiente no productivo autorizado.
- Esperar sin esqueleto hasta que el CORE exista. Se descarta para el trabajo local: el adaptador y el simulador permiten avanzar POS y carta sin fingir la integración.

## Consecuencias

Habrá un periodo con identidad local de Fadwa que después deberá ceder el maestro, o quedarse si DA-03 decide que Fadwa opera su propia identidad de local. Ese periodo es deuda explícita. Un simulador en verde no cierra VT-04, VT-05 ni DA-03.

## Cumplimiento y verificación

No hay cliente HTTP hacia Railway de Herencia en los esqueletos. Cualquier PR que añada una URL de producción del hotel sin un ambiente de prueba autorizado se rechaza.
