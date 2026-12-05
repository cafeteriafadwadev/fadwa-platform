# servicio

Base de la plataforma de Fadwa, tomada del servicio de Herencia (SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, solo código y migraciones; sin datos ni base del hotel).

## Qué incluye (fase A)

Acceso (sesión, 2FA TOTP, Google), roles, auditoría, idempotencia, productos y stock por bodega, facturas y notas de crédito de proveedor, conciliación bancaria. Migraciones recortadas (`migraciones/`): 23, aplicables sobre una base vacía.

## Fidelización parametrizable (puntos)

La definición del programa de puntos vive aquí y no en el código de quien atiende al cliente:
niveles, multiplicadores, doble puntos, bonos, vencimientos, cupones y catálogo de recompensas.
`servicio/fidelizacion.py` valida con un esquema estricto, guarda un borrador editable y publica
versiones inmutables (el trigger de la migración `0100` impide modificarlas, incluso por SQL).
Los niveles ya publicados no se pueden quitar ni renombrar.

| Ruta | Quién | Para qué |
|---|---|---|
| `GET /fidelizacion/reglas` | administración, dueño, caja | reglas publicadas |
| `GET/PUT /fidelizacion/borrador` | administración | ver y editar el borrador |
| `POST /fidelizacion/simular` | administración | puntos de una compra con la publicada o el borrador |
| `POST /fidelizacion/borrador/publicar` | administración (Idempotency-Key) | nueva versión |
| `GET /fidelizacion/versiones` | administración, dueño, caja | historial |
| `GET /servicio/fidelizacion/reglas` | club y POS, con `X-Servicio-Token` | reglas publicadas con ETag |

### Pantalla de administración

`/admin/fidelizacion/` (HTML, JS y CSS propios, con la marca de Fadwa, sin frameworks ni scripts en línea; CSP estricta): editor del borrador por secciones, simulador de puntos, historial de versiones y publicación con vista previa de los cambios y nota. Las claves de los niveles ya publicados se muestran bloqueadas. Quien no es administración (dueño, caja) ve las reglas publicadas en solo lectura. Archivos en `servicio/static/fidelizacion/`; la lógica sin DOM está en `modelo.js` y se prueba con `node --test servicio/tests/js/*.mjs`. Las tipografías (Jost y Cormorant Garamond) y el logo vienen del club, con sus licencias en `static/fidelizacion/fuentes/`.

El token de servicio es `FIDELIZACION_TOKEN_SERVICIO` (mínimo 32 caracteres); sin él la ruta responde 503.
Los valores de `REGLAS_INICIALES` son solo el punto de partida de un borrador, no una decisión de negocio.

## Qué no incluye

Todo lo propio del hotel (reservas, habitaciones, huéspedes, canal público, agente). Cobro, caja, contabilidad, imputación y crédito de clientes quedan para la fase B: en el original dependen de `reservas` y hay que reexpresarlos sobre pedidos de cafetería.

## Pendiente de decisión

- Roles de cafetería: hoy el catálogo trae solo los transversales (súper administrador, dueño, administrador, caja). `roles.py` y `core/.../roles.py` aún nombran `admin_hotel`, `recepcion` y `aseo`.
- Categorías de producto: el modelo conserva `minibar` del original.

## Correr en local

```text
createdb -O plataforma fadwa_dev
DATABASE_URL=postgresql://plataforma:plataforma@127.0.0.1:5432/fadwa_dev \
ADMIN_USUARIO=admin ADMIN_CLAVE=<clave> EMPRESA_ID=EMP-FADWA-LOCAL EMPRESA_NOMBRE="Fadwa (local)" \
EMPRESA_ES_SINTETICA=1 python -m servicio
```

Sin pruebas portadas todavía: las del original usan la aplicación del hotel y se reescriben para esta.
