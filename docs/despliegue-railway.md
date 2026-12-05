# Despliegue de la API en Railway

`railway.toml` (raíz) define cómo se construye y arranca la API cuando un servicio de Railway está conectado a este repo. No contiene secretos ni variables.

| Paso | Comando | Qué hace |
|---|---|---|
| Build | Railpack, Python según `.python-version` (3.12) | instala `requirements.txt` |
| Pre-deploy | `python -m servicio.migrar` | aplica las migraciones pendientes de `servicio/migraciones/` (0001–0108) en una transacción por archivo; si falla, el despliegue no avanza |
| Arranque | `python -m servicio` | uvicorn en `SERVICIO_HOST`:`PORT` |
| Healthcheck | `GET /readiness` | 200 con el número de migraciones si la base responde; 503 si no |

`GET /salud` responde 200 sin tocar la base (vida del proceso).

## Variables del servicio

Obligatorias para arrancar:

| Variable | Valor | Nota |
|---|---|---|
| `DATABASE_URL` | referencia `${{Postgres.DATABASE_URL}}` del entorno | base propia; nunca la del hotel |
| `SERVICIO_HOST` | `0.0.0.0` | por defecto escucha solo en 127.0.0.1 |
| `MIGRAR_AL_ARRANCAR` | `0` | migra el pre-deploy, no el arranque; con pendientes el proceso no arranca |
| `COOKIE_SEGURA` | `1` | obligatoria si `ORIGEN_FRONT` no es local |
| `ADMIN_USUARIO`, `ADMIN_CLAVE` | secreto | con la tabla de usuarios vacía el proceso no arranca sin ellas; crean el primer administrador |

Datos de la empresa (si faltan se usa una empresa sintética `EMP-SINTETICA-001`): `EMPRESA_ID`, `EMPRESA_NOMBRE`, `EMPRESA_RUT`, `EMPRESA_TITULAR`, `EMPRESA_ES_SINTETICA`.

Cuando exista el front: `ORIGEN_FRONT`, `FRONT_URL`; para la landing `ORIGEN_LANDING`.

Opcionales: `ADMIN_EMAIL`, `SUPER_ADMIN_USUARIO`, `SUPER_ADMIN_EMAIL`, `SESSION_HORAS`, `LOG_NIVEL`, `PERIMETRO_MODO`, `TAREAS_DE_FONDO`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`, `SMTP_HOST`, `SMTP_PUERTO`, `SMTP_USUARIO`, `SMTP_CLAVE`, `SMTP_REMITENTE`, `AVISO_CORREO_DESTINO`, `WHATSAPP_*`, `AVISO_WHATSAPP_*`, `RECAPTCHA_SECRET_KEY`, `MODELO_*`, `GEMINI_*`.

## Verificación después de desplegar

1. `GET /salud` → 200.
2. `GET /readiness` → 200 y `"migraciones": 32` (0001–0108).
3. `POST /sesion` con credenciales inválidas → 401; con el administrador → 200 (pide activar TOTP).

Probado localmente con PostgreSQL 16 y Python 3.12: el pre-deploy aplica las 32 migraciones y repetirlo no aplica ninguna; sin `ADMIN_USUARIO`/`ADMIN_CLAVE` o con migraciones pendientes el proceso se niega a arrancar.

## Cuidado

`railway.toml` aplica a cualquier servicio de Railway que despliegue desde este repo. El servicio `platform` de staging (servidor en memoria del #146) se subió desde otra rama con `railway up`; no lo redesplegar desde `main` con este archivo.
