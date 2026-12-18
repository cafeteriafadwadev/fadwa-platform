# ADR-005 — Sistema visual compartido

Estado: propuesto
Fecha: 2026-12-02
Decide: pendiente de la decisión de identidad. El código DA-06 no se usa: en v1.1 significa gobernanza de precios y en la adenda v1.2 significa identidad visual
Consultados: CSS en línea de la portada y `carta.css` servidos el 2026-12-02; tabla HEX de la adenda v1.2

## Contexto

El sitio real tiene dos paletas. La portada usa teal `#4FACAD` y dorado `#C9A45C` sobre un fondo de color. La carta y su administración usan fondo crema `#f8f4eb`, teal `#307f80` y dorado `#b69143`. El marrón `#362114` coincide. Las fuentes son Cormorant Garamond y Jost. La adenda trae otra paleta, verde `#23463E` y dorado `#C5A35D`, y advierte que es una hipótesis, no una extracción. Sustituir el sitio por una plantilla genérica rompería la marca.

## Decisión

Los tokens de trabajo son los dos juegos observados, en un solo `tokens.json` con versión `observed-2026-12-02`, guardado en platform y consumido por landing. No se adopta la paleta de la adenda. La portada sigue la familia hub y la carta, el QR y la operación futura siguen la familia menu. No se unifican los teals hasta que diseño lo apruebe. No se abre un tercer repositorio de design system.

## Alternativas consideradas

- Usar la paleta de la adenda por ser el documento más nuevo. Se descarta: no está aprobada, no sale del CSS y choca con el sitio que los clientes ven. Volvería a usarse solo si Gerencia la aprueba como reemplazo y se actualizan las dos pantallas juntas.
- Unificar ya al teal de la portada. Se descarta: la carta, que es la superficie larga, usa el otro. Unificar después de una decisión de diseño, no durante la auditoría.
- Copiar el CSS del hotel Herencia. Se descarta: es otra marca.

## Consecuencias

Los componentes nuevos tienen que declarar qué familia usan. Un botón de caja con el fondo decorativo de la portada sería un error. El contraste WCAG no está medido. El logotipo copiado al esqueleto espera confirmación de uso.

## Cumplimiento y verificación

`DESIGN_SYSTEM.md` cita cada valor y su pantalla de origen. Una prueba automática futura debe fallar si aparece `#23463E` o `#C5A35D` como token de marca antes de que exista una versión aprobada que los introduzca.
