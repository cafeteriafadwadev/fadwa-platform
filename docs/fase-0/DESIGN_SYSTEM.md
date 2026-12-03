# Sistema visual

Estado: extracción del sitio público el 2026-12-02. No es un design system aprobado. DA de identidad sigue abierta, y el código DA-06 está en colisión entre la pauta v1.1 y la adenda v1.2.

La paleta HEX de la adenda no se usa. Su propio texto la declara hipótesis. Los valores de abajo salen del CSS servido por `www.cafeteriafadwa.com`.

## Activos

| Activo | Origen | Nota |
|---|---|---|
| Logotipo | `https://www.cafeteriafadwa.com/img/logo-fadwa.png` | Copia de trabajo en `repos/fadwa-landing/design-system/assets/`. Licencia de uso interno asumida por ser el sitio de la cafetería; falta el visto bueno de Gerencia |
| Tipografía | Cormorant Garamond (títulos) y Jost (texto), Google Fonts | Pesos observados: 500, 600 y 700 en la serif; 400, 500 y 600 en la sans |
| Ornamento | Celosía de ocho puntas en la portada, opacidad 0,05 | SVG en línea, color crema |
| Voz | «Café Cultura», árabe-palestina, Chillán | No reemplazar por un tono de producto SaaS |
| Instagram | `https://instagram.com/fadwacafecultura` | Enlace vigente en la portada |
| Reseñas | `https://maps.app.goo.gl/fWyDZrN2R5HhdehF8` | Enlace vigente en la portada |

## Dos familias observadas

Hay que conservar las dos hasta que diseño elija una. Unificarlas ahora sería sustituir la identidad.

### Portada (enlace corto, fondo verde azulado)

| Token | Valor |
|---|---|
| `hub.teal` | `#4FACAD` |
| `hub.teal-deep` | `#3E9698` |
| `hub.brown` | `#362114` |
| `hub.brown-soft` | `#4A2F1D` |
| `hub.gold` | `#C9A45C` |
| `hub.gold-light` | `#EBD9AC` |
| `hub.cream` | `#F7F0E2` |

El texto de la portada va en crema sobre el teal. El ancho de contenido es 420 px.

### Carta y administración

| Token | Valor |
|---|---|
| `menu.cream` | `#f8f4eb` |
| `menu.paper` | `#fffdf7` |
| `menu.brown` | `#362114` |
| `menu.muted` | `#746557` |
| `menu.teal` | `#307f80` |
| `menu.teal-light` | `#e4eeea` |
| `menu.gold` | `#b69143` |
| `menu.line` | `#dfd8ca` |
| `menu.danger` | `#963e32` |

El marrón `#362114` es el único color repetido con exactitud en las dos pantallas. El teal y el dorado cambian.

Ancho de página de la carta: 1.140 px. Cortes ya escritos en `carta.css`: 1.400, 1.000, 760, 600 y 540 px. La carta tiene enlace para saltar al contenido, foco visible y `prefers-reduced-motion`. Eso se conserva.

## Distribución

Un solo archivo versionado: `repos/fadwa-platform/design-system/tokens.json`, campo `version: observed-2026-12-02`. Landing lo referencia; no edita otra paleta. Cuando Gerencia apruebe, la versión cambia y los dos frentes consumen esa versión. No hace falta un tercer repositorio.

## Experiencia

- Público: carta legible en el teléfono, categorías, variantes y precio antes de confirmar. El pedido QR todavía no existe en el sitio.
- Operación: los controles táctiles de caja y cocina todavía no existen. Cuando existan, usan la misma familia de la carta (marrón, crema, teal `#307f80`) y evitan el fondo decorativo de la portada.
- Administración actual: ya está en `admin.html` con la familia de la carta. Es el precedente visual del panel, no el panel de la plataforma.

## Pruebas que faltan

Contraste medido contra WCAG, captura de 360, 768 y 1.440 px, y recorrido de teclado. El CSS declara foco y salto de contenido; no se recorrió con lector de pantalla en esta sesión.

## Carta

No se carga el menú de 138 ítems como catálogo de plataforma. El conteo y el hash están en `AS_IS.md`. La migración espera cotejo humano de productos, precios, variantes y duplicados aparentes.
