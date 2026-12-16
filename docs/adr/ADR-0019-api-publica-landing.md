# ADR-0019 — API pública de lectura para el borde landing

Estado: propuesto (fases 1 a 3 implementadas, sin ACCEPTED)
Fecha: 2026-12-16
Decide: pendiente de Gerencia / Cristóbal (corte de lectura pública; www intacto)
Consultados: `Fadwa_SDD_v1.1`, `fase-0/API_CONTRACTS.md`, RF-010, RF-004, RF-050; carta operativa en `carta_sucursal` + `producto_versiones`

## Contexto

Landing debe mostrar la carta vigente sin base operativa propia. Hoy el borde reenvía `GET /api/menu` del sitio Railway (`www`). Platform ya versiona precio y estación al publicar (`publicar_producto`), pero no exponía un contrato público. Mezclar sesión de cajero con la carta del visitante rompería el perímetro.

## Decisión

1. **Platform es dueña** del contrato `/api/v1/public`. Landing solo consume; no escribe catálogo ni tiene DB operativa.
2. **Fase 1 (esta ADR):** lectura `GET /catalog`, `GET /categories`, `GET /availability`. Fuente de proyección: carta operativa vigente en `carta_sucursal` + `producto_versiones` de la sucursal configurada (`PUBLIC_SUCURSAL_ID`, default `CENTRO`). El acto que cambia lo expuesto es `publicar_producto` (RF-010). Una tabla/comando de «revisión publicada» separada del borrador operativo queda para fase 2.
3. **Transición:** landing usa `MENU_SOURCE=legacy|platform` (default `legacy`). Staging y www no cambian DNS; el default permanece legacy hasta activación explícita.
4. **Auth de servicio:** `Authorization: Bearer <PUBLIC_API_TOKEN>`. Sin token → `401`. No es la sesión del cajero.
5. **Prohibiciones de payload:** costo, margen, stock/cantidades, receta, PII (email, teléfono), proveedores, datos de caja o clientes.
6. **Disponibilidad:** señal comercial `disponible|agotado|no_publicado` sin unidades de inventario.
7. **Pedidos públicos (RF-050):** el diseño del contrato `POST/GET /orders` queda nombrado aquí; la implementación es fase 3 (Idempotency-Key, RF-004; landing no inventa pedido si platform responde `503`).

## Alternativas consideradas

- Seguir solo con el proxy a `www` / Railway. Se descarta como estado final: no hay versiones inmutables ni dueño único del catálogo operativo.
- Exponer la carta interna de caja (`/cafeteria/...`) con cookie de sesión. Se descarta: mezcla visitante y operador y filtra campos internos.
- Esperar la tabla de «revisión publicada» antes de cualquier lectura. Se pospone a fase 2; en fase 1 la carta operativa ya es la fuente demostable.

## Consecuencias

Hay un token compartido entre landing y platform. Un cambio incompatible del contrato sube de `v1` a `v2`. Hasta activar `MENU_SOURCE=platform` en un ambiente, el comportamiento público observado no cambia. Revertir fase 1 es quitar el router y volver el flag a `legacy`.

## Cumplimiento y verificación

- OpenAPI `contracts/public-api.yaml` vigente: **`0.3.1-orders-mesa`** (antes 0.1.0-catalog → 0.2/0.3).
- Pruebas en `servicio/public/tests/`: 401, sin secretos, revisión publicada, 304, pedidos + mesa, E2E UI.
- Landing: dual-read `MENU_SOURCE`; pedidos UI con `ORDERS_ENABLED`; 502/503 sin inventar carta/pedido.
- RF trazados: RF-010 (TESTED), RF-004 (idempotencia orders), RF-050 (TESTED, no ACCEPTED).

## Actualización fases 2 y 3 (2026-12-16)

- **Revisión publicada (RF-010, CP-01.03):** migración 0120. `publicar_producto` sigue siendo operativo (POS). El público
  solo ve la última `catalogo_revisiones` de la sucursal, creada por `publicar_catalogo_publico` (gerencia y administración,
  con auditoría y outbox `CatalogoPublicado`; sin cambios en la carta devuelve la misma revisión). Revisiones inmutables.
  Un cambio de precio no sale a landing hasta publicar. La señal agotado/disponible sigue siendo viva y por eso entra al ETag.
- **Pedidos (RF-050, RF-004):** migración 0121. `POST /orders` crea cuenta, líneas, unidades y comanda en el núcleo real
  (cocina y caja lo ven), al precio de la revisión que vio el cliente. `Idempotency-Key` obligatoria; mismo cuerpo repite la
  respuesta, otro cuerpo da 409. Cuerpo cerrado: `items`, `name` (nombre de pila) y `mesaId` opcional; sin contacto ni montos.
  Pago en el local.
- **Mesa / QR (SDD-17):** el QR apunta a `carta.html?mesa=<id>`. Landing incluye `mesaId` en el POST. Platform exige que la mesa
  exista en `PUBLIC_SUCURSAL_ID` (mesa ajena → 422) y la deja en la cuenta. Sin `mesaId` = mostrador/retiro. No hay generación
  de QR firmado todavía (decisión de impresión/despliegue).
- **Pendiente:** aprobación de dos personas para publicar (decisión de negocio), push de estado, pago en línea (Getnet/VT),
  y activación en staging (`MENU_SOURCE=platform`, `ORDERS_ENABLED=1`) por decisión explícita.
- **CI:** `pytest.ini` no incluía `servicio/public/tests`; ahora sí.

### Cumplido vs pendiente (2026-12-16)

| Fase | Estado |
|---|---|
| 1 lectura `catalog/categories/availability` + ETag/304 | Cumplida, TESTED |
| 2 revisión publicada inmutable + `publicar_catalogo_publico` | Cumplida, TESTED |
| 3 `POST/GET /orders` + UI pedido + `mesaId` vía `?mesa=` | Cumplida, TESTED; falta push y pago en línea |
| 4 contrato fijado en landing + fixtures reales | Cumplida |
| `promotions`, `events` | Pendiente, requieren aprobación de contenido |
| Aprobación de dos personas para publicar | Pendiente, decisión de negocio |
| Getnet, SII, Nubox, Previred (RF-041 a RF-045) | Fuera de alcance: BLOCKED por VT-01 a VT-05; no hay adapter real |
| Activación en staging (`MENU_SOURCE=platform`, `ORDERS_ENABLED=1`) | Sin hacer; requiere decisión explícita |
