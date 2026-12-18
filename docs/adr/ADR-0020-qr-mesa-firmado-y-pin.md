# ADR-0020 — QR de mesa firmado y PIN de presencia

Estado: propuesto (implementado en local, sin ACCEPTED). Enmendado el 2026-12-18: token opaco (ver «Enmienda»)
Fecha: 2026-12-16
Relacionado: SDD-17 / RF-050 (QR validado: token inválido o expirado, abuso, mesa ajena), ADR-0019, RF-010
Decide: pendiente de Gerencia (los valores de vigencia y bloqueo son parámetros, no firmas)

## Contexto

Con `?mesa=M7` en claro cualquiera podía cargar un pedido en la mesa 7 desde fuera del local. El fallo no era que el
sistema asignara mesas al azar, sino que el id de mesa viajaba sin prueba de presencia. SDD-17 ya anticipa el caso.

## Decisión

1. **Capa A, token de mesa opaco.** El QR lleva `?m=<token>`, no el id. El token es un string aleatorio de 256 bits
   (`secrets.token_urlsafe(32)`) sin contenido legible. Platform guarda solo `HMAC-SHA256(MESA_QR_SECRET, token)`
   (`mesas_qr.token_hash`) y la expiración (`expira_en`); landing solo reenvía. Un token inventado, editado, rotado o de
   otra sucursal da `422 qr_invalido`. Vigencia por defecto 180 días.
   **Rotación:** cada mesa tiene una `época`; emitir de nuevo reemplaza la huella y sube la época, y el token anterior
   deja de existir.
2. **Capa B, PIN de mesa.** Cada emisión crea además un PIN de 4 dígitos que se muestra una sola vez (impreso o en un
   display en la mesa). Platform guarda solo `HMAC(secreto, mesa|época|pin)`. El pedido con mesa exige token **y** PIN:
   «tengo el enlace» más «estoy frente a la mesa».
3. **Capa C, reglas de abuso.**
   - 5 PIN incorrectos seguidos bloquean la mesa 10 minutos (`429 mesa_bloqueada`).
   - Landing limita 10 envíos por minuto por IP.
   - **Una mesa con cuenta abierta no recibe otra cuenta** por QR (`409 mesa_ocupada`): se pide en caja.
   - Caja, administración y gerencia pueden **cerrar y reabrir el canal QR** de una mesa (`409 qr_cerrado`).
4. **Sin token no hay mesa.** `mesaId` en claro deja de existir en el contrato (`422`). Un pedido sin token es de
   **mostrador o para llevar**, sin mesa inventada.
5. **Delivery es otro canal** (dirección, ventana horaria, identidad de cliente, cola propia). No reutiliza `mesaId` ni
   el PIN de mesa para fingir presencia. No se implementa aquí.

## Permisos nuevos (RF-050)

`rotar_qr_mesa`: administración y gerencia. `cerrar_canal_qr`: caja, administración y gerencia.

## Consecuencias

- Contrato `0.4.0` (rompe `mesaId`); `0.4.1-qr-opaco` quita además `mesaId` de la respuesta. Landing cambia a `?m=` y pide el PIN.
- Emitir un QR **no es idempotente a propósito**: cada llamada rota el PIN, y guardarlo para repetir la respuesta dejaría un
  secreto en texto plano en la tabla de idempotencia. Cerrar y abrir el canal son idempotentes por naturaleza.
- Sin `MESA_QR_SECRET` (mínimo 32 caracteres) platform responde `503 qr_no_configurado` a los pedidos con mesa y no emite QR.
- Pendiente de decisión de negocio: sumar un pedido QR a la cuenta ya abierta de la mesa (hoy se rechaza), y si el PIN debe
  mostrarse en un display que rote solo.

## Verificación

`servicio/public/tests/test_mesa_qr.py` (firma, caducidad, rotación, PIN, bloqueo, canal cerrado, mesa ocupada) y los E2E
`e2e_public.py`, `e2e_roles.py` y `e2e_vivo.py`.

## Enmienda 2026-12-18: token opaco

- **Por qué:** el token firmado no se podía falsificar, pero su cuerpo se decodificaba (base64) y revelaba empresa, sucursal,
  mesa (`M7`), época y vencimiento. Eso sirve para planear abuso dirigido (qué mesa bloquear, cuántas hay, cuándo vence).
- **Qué cambia:** el token es aleatorio y opaco; se resuelve por búsqueda de su HMAC. Se agrega la migración `0124`
  (`token_hash` único, `expira_en`) con su reversión. Una filtración de la tabla no entrega QR válidos.
- **Consecuencia:** los QR emitidos antes de `0124` no tienen huella y dejan de valer; hay que reemitirlos.
- **Respuesta pública:** `POST /orders` ya no devuelve `mesaId`.
- **Sin cambio:** PIN, bloqueo por mesa, límite por IP, mesa ocupada, cierre de canal y permisos.
