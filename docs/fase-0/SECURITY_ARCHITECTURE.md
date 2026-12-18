# Arquitectura de seguridad

Estado: diseño propuesto para los dos repositorios. No es una auditoría de intrusión del sitio actual. No se intentó entrar a la administración.

## 1. Superficie actual, solo observación

`admin.html` está en una URL pública, con `noindex`. El cliente pide usuario y contraseña, ofrece cambio de contraseña de al menos 12 caracteres y un alta inicial con clave de servidor. No se ve un segundo factor en ese cliente. No se comprobó la cookie, el almacenamiento de la clave ni si el alta sigue abierta.

`GET /api/menu` no devolvió costos, existencias ni datos de personas. Sí devuelve `version` e `id` del producto. El token de pedido del contrato futuro no debe reutilizar ese id como secreto.

El repositorio Herencia no contiene `.env`. Esa regla se mantiene. Este workspace no debe recibir volcados de la base de la carta ni de la base del hotel.

## 2. Principios para Fadwa

- Platform autentica a las personas. Landing autentica solo a su propio servicio contra platform.
- Cuentas de caja, administración, finanzas y publicación de precios: segundo factor. El sitio actual no sirve de modelo en ese punto.
- Autorización por rol, empresa, unidad y sucursal, decidida en el servidor. Un identificador de otra sucursal no devuelve datos (SDD-01, CP-01.04).
- La carta pública es una proyección. Un usuario de landing no lista pedidos ajenos, costos ni cantidades.
- `POST` públicos con límite de tasa, cuerpo acotado e idempotencia.
- CORS de platform: solo los orígenes de landing y del front operacional. Sin comodín.
- Secretos distintos por servicio y por ambiente. El secreto de la carta actual no se copia al repositorio nuevo.
- Auditoría de operadores append-only para el rol ordinario. Un cambio de precio guarda actor, revisión anterior y nueva.
- Dependencias: el CI previsto nombra Gitleaks, Semgrep y revisión de dependencias. CodeQL y OWASP ZAP entran cuando haya un ambiente autorizado, no contra el Railway de producción.
- Respaldos: no hay ensayo de restauración de Fadwa. No se declara recuperable.

## 3. Amenazas que el diseño ya reconoce

| Riesgo | Tratamiento |
|---|---|
| IDOR de mesa o pedido | Token opaco y ámbito de sucursal en cada lectura |
| Publicar un precio de más | La escritura de catálogo no está en el contrato público. Landing no tiene esa ruta |
| Mezclar datos del hotel | Sin tablas compartidas. Adaptador con contrato. El simulador usa datos sintéticos |
| Filtración por FMI | El worker no recibe PII ni escribe precios. Fuentes externas son datos no confiables |
| Secreto en Git | `.env` ignorado. Gitleaks en el flujo previsto. No se importó el historial de Herencia |
| Alta inicial abierta en la carta actual | Pendiente de que el responsable del Railway confirme si `/api/auth/setup` sigue habilitado. No se probó |

## 4. Lo que no se hace en esta fase

No se rota la contraseña de la carta, no se cambia DNS, no se corre un escáner contra producción y no se copia `admin.js` a los repositorios nuevos.
