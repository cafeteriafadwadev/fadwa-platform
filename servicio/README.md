# servicio

Base de la plataforma de Fadwa, tomada del servicio de Herencia (SHA `1b8ab6a6c89f04a9ba1650297a52a0372112e325`, solo código y migraciones; sin datos ni base del hotel).

## Qué incluye (fase A)

Acceso (sesión, 2FA TOTP, Google), roles, auditoría, idempotencia, productos y stock por bodega, facturas y notas de crédito de proveedor, conciliación bancaria. Migraciones recortadas (`migraciones/`): 23, aplicables sobre una base vacía.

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
