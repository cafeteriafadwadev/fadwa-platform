# Contratos de API

Estado: propuesta. No hay servidor que los implemente. El contrato canónico futuro vive en `repos/fadwa-platform/contracts/`. Landing no mantiene otra copia editable.

## 1. Contrato observado hoy (no es el objetivo)

Host: `https://www.cafeteriafadwa.com`. Inferido del JavaScript público el 2026-12-02. No se ejercieron las rutas de sesión ni de administración.

| Método y ruta | Quién la usa | Datos vistos |
|---|---|---|
| `GET /api/menu` | `carta.js` | Categorías e ítems públicos. Sin costo ni stock |
| `GET /api/session` | `admin.js` | No consultada |
| `POST /api/auth/login` | `admin.js` | No llamada |
| `POST /api/auth/logout` | `admin.js` | No llamada |
| `POST /api/auth/setup` | `admin.js` | Alta inicial; no llamada |
| `POST /api/auth/password` | `admin.js` | No llamada |
| `GET/POST /api/admin/menu` | `admin.js` | No llamada |
| `PUT/DELETE /api/admin/menu/{id}` | `admin.js`, envía `version` | No llamada |

Ese servicio mezcla lectura pública y administración de carta. El objetivo los separa.

## 2. Contrato objetivo, dueña platform

Prefijo `/api/v1/public`. Autenticación de servicio entre landing y platform, no la sesión del cajero. El visitante no recibe una clave de platform.

| Método y ruta | Uso | No incluye |
|---|---|---|
| `GET /api/v1/public/catalog` | Revisión publicada de una sucursal | Costo, margen, stock, proveedor, datos de clientes |
| `GET /api/v1/public/categories` | Orden y nombres publicados | Productos inactivos |
| `GET /api/v1/public/promotions` | Promociones vigentes ya aprobadas | Reglas internas de margen |
| `GET /api/v1/public/events` | Eventos aprobados para el sitio | Costos del evento |
| `GET /api/v1/public/availability` | Señal comercial: disponible, agotado o no publicado | Cantidades de inventario |
| `POST /api/v1/public/orders` | Pedido QR o mostrador público | No confirma pago ni descuenta inventario por su cuenta; platform decide |
| `GET /api/v1/public/orders/{token}` | Seguimiento opaco del pedido de quien lo creó | No acepta el id interno incremental |

### Reglas comunes

- Versión de URL. Un cambio incompatible sube de `v1` a `v2`. Los campos nuevos opcionales no rompen `v1`.
- `POST` exige `Idempotency-Key`. La misma clave y el mismo cuerpo devuelven el mismo resultado. La misma clave y otro cuerpo responden `409`.
- Paginación: `limit` y `cursor`. Sin páginas por offset en catálogos grandes.
- Caché: `ETag` de la revisión publicada. Landing puede cachear el catálogo y debe revalidar.
- Errores: `400` cuerpo inválido, `401` servicio no autenticado, `403` sucursal no autorizada, `404` token desconocido, `409` conflicto, `422` regla de negocio, `429` límite, `503` platform no disponible. Landing no inventa un pedido local si platform responde `503`.
- Límite de tasa en landing y de nuevo en platform.
- El token de seguimiento de pedido no es el id de base ni el de otra mesa.
- Disponibilidad no revela unidades. «Agotado» es una decisión de publicación, no un kardex.

### Proyección de producto

Contrato vigente `0.5.0` (`contracts/public-api.yaml`): `id` estable, `title`, `description`, `price` entero CLP, `currency`, `variants[]` con `id`/`name`/`price`, `note`, `categoryId` (categoría comercial), `station` (estación de preparación), `revision`. El `version` interno de edición puede no salir al público; sale la revisión publicada. Pedidos admiten `variantId` opcional.

## 3. Lo que platform no expone en este contrato

Costos, recetas, lotes, cantidades, compras, caja, documentos tributarios, créditos, puntos identificables, usuarios y recomendaciones no aprobadas.

## 4. Prueba de contrato

Cuando ambos repos existan en CI, landing guarda el OpenAPI publicado por platform en el release y compara las respuestas de un fixture. Hoy el archivo OpenAPI está en el esqueleto y no tiene servidor detrás. Eso no cuenta como contrato verificado.

## 5. Relación con `/api/menu`

Durante la convivencia, un adaptador de lectura puede traducir la revisión publicada de platform al forma que la carta actual entiende, o la carta nueva puede leer el contrato v1. No se escriben precios en los dos sistemas a la vez. Hasta la decisión de catálogo (la adenda la llama DA-07, código en colisión con la pauta v1.1), el sistema que manda en la web sigue siendo el Railway actual.
