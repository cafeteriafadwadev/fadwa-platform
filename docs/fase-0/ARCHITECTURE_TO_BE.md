# Arquitectura objetivo — dos aplicaciones, un catálogo

Estado: propuesta de trabajo del 2026-12-02. No sustituye a DA-01 ni a DA-03, que siguen sin firma. El detalle de la decisión está en `ADR-001` a `ADR-005`.

## 1. Forma

```text
Visitante y QR                Personal de Fadwa
        |                            |
        v                            v
fadwa-landing                   fadwa-platform
front Vercel                    front Vercel
API pública Railway             API transaccional Railway
        |                            |
        +---- contrato versionado ---+
                                     |
                     PostgreSQL de Fadwa
                     workers FMI (mismo repo, otro servicio)
                                     |
                     adaptadores hacia CORE Herencia
                     cuando exista contrato
                     simulador mientras no exista
```

`fadwa-platform` es la dueña propuesta del catálogo, el precio, el pedido, la promoción y la fidelización de Fadwa. `fadwa-landing` solo muestra la proyección pública y entrega pedidos o formularios por ese contrato.

El sitio Railway actual permanece como sistema vigente hasta que una publicación nueva se apruebe. No es el backend objetivo y no se apaga en esta fase.

## 2. Por qué dos repositorios y no un clon de Herencia

Herencia ya es un monolito hotelero en producción, con empresa titular, migraciones y datos de ese negocio. Copiarlo entero arrastraría habitaciones, huéspedes y secretos de despliegue al alcance de una cafetería.

La arquitectura v1.1 pide una aplicación modular con una base relacional, no una constelación de microservicios. Los dos repositorios respetan esa idea de este modo:

- Platform es el monolito modular gastronómico.
- Landing es un borde público sin base operacional.
- El CORE compartido no se reimplementa. Tampoco se finge que ya es un servicio: hoy está embebido en el hotel.

La condición para volver a un solo repositorio sería que Gerencia rechace el borde público separado y acepte que la carta viva en el mismo proceso que la caja. Hasta esa firma, el borde queda separado para que un fallo o un cambio de la web no despliegue la caja.

## 3. Dominios dentro de platform

Se adaptan a convenciones del servicio Herencia (módulos Python y migraciones numeradas), no a una carpeta nueva por moda:

`identity`, `tenancy`, `catalog`, `pricing`, `pos`, `orders`, `kitchen`, `inventory`, `procurement`, `suppliers`, `treasury`, `payments`, `reconciliation`, `fiscal`, `loyalty`, `campaigns`, `analytics`, `integrations`, `audit`.

`identity` y `tenancy` nacen como adaptador. Si DA-03 confirma que el CORE es el dueño, ese paquete deja de persistir usuarios y solo consume el contrato. Si el CORE sigue sin contrato, el adaptador corre contra un simulador con datos sintéticos y no contra la base del hotel.

## 4. Publicación de precio

Regla objetivo, alineada con SDD-01 CP-01.03 y con la adenda todavía no aprobada:

1. Un precio nuevo se aprueba en platform y crea una revisión de catálogo.
2. Landing lee solo esa revisión publicada.
3. Una venta ya cerrada conserva el precio y la receta congelados en la línea.
4. Una recomendación de inteligencia no escribe el precio.

Hoy el paso 1 y 2 ocurren dentro del Railway de la carta, sin el paso 3, porque ahí no hay ventas. Por eso el flujo actual no se presenta como el cumplimiento de la regla.

## 5. Inteligencia de mercado

Vive en `workers/market-intelligence` del mismo repositorio platform, con red y secretos distintos a los de la caja. Lee ventas agregadas y fuentes autorizadas. Escribe recomendaciones con fuente, fecha, hipótesis, confianza, impacto y método. No escribe catálogo ni campañas.

Osintgram queda fuera hasta cerrar licencia, condiciones de Instagram, privacidad y costo. No hay simulador que pretenda ser esa integración.

## 6. Lo que sigue fuera

Pagos reales, DTE, Getnet, Nubox, Previred, puntos de Mikhail, DNS, y cualquier escritura en Hotel Herencia.
