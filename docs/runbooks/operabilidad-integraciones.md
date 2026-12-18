# Runbook · fallos de integración (RF-063, SDD-19, CA-19.08)

Qué hacer cuando un consumidor de la bandeja de salida (outbox) falla: un aviso en la aplicación, quién lo ve, cómo reintentar y cómo comprobar que no se filtró nada.

## Cómo se detecta
- Cada evento se entrega a un consumidor con `servicio.core.operabilidad.procesar_con_alertas`. Un fallo **no detiene** a los demás eventos.
- Cada intento fallido queda en `fallos_integracion` con: empresa, sucursal, consumidor, operación (tipo de evento), referencia (id del agregado), código de seguimiento (`correlacion`), número de intentos y **solo la clase del error** (por ejemplo `ConnectionError`).
- Al tercer intento (`UMBRAL_POR_DEFECTO = 3`) el evento pasa a `en_revision`, deja de reintentarse solo y sale un aviso dentro de la aplicación (`notificaciones`) a **administración** y **gerencia** de ese ámbito.
- El mismo hecho sale en el log JSON como `fallo_integracion` con empresa, sucursal, consumidor, operación, intentos y clase del error.

## Qué dice el aviso
«Falló la integración «<consumidor>»: <operación>». Ámbito: empresa / sucursal. Operación y referencia. Intentos. Código de seguimiento. **No** trae la carga del evento ni el mensaje del error.

## Quién ve y quién reintenta
| Acción | Roles |
|---|---|
| Ver los fallos del ámbito (`GET /cafeteria/operabilidad/fallos`) | administración, gerencia, auditoría |
| Reintentar (`POST /cafeteria/operabilidad/fallos/{id}/reintento`) | administración, gerencia |

Cada rol ve solo su sucursal: un fallo de otra sucursal responde como si no existiera (404). Administración, finanzas y gerencia operan con segundo factor (RF-060).

## Pasos
1. Abrir el aviso y anotar consumidor, operación, referencia y código de seguimiento.
2. Buscar el código de seguimiento en los logs (`correlacion`) para ver el contexto del servicio. El mensaje original del proveedor **no** se guarda a propósito: se consulta en el sistema del proveedor.
3. Resolver la causa (credencial vencida, proveedor caído, dato inválido). Si el proveedor es externo y aún no hay contrato real, el consumidor sigue **simulado**: simulación no acredita integración.
4. Reintentar con `POST …/reintento`. El evento vuelve a la cola; el consumidor lo procesa **una sola vez** (se borra su marca de consumo solo para ese evento).
5. Comprobar que el fallo quedó `recuperado` (`GET …/fallos?todos=true`) y que el efecto ocurrió una vez.
6. Si vuelve a fallar tres veces, sale un aviso nuevo; escalar a Cristóbal Herrera (responsable de desarrollo).

## Verificación sin fuga de datos
`servicio/cafeteria/tests/test_operabilidad.py` simula un proveedor que responde con un secreto y un correo en el mensaje del error, y comprueba que ni el registro, ni los avisos, ni la auditoría, ni el log los contienen.

## Reversión
`servicio/migraciones/reversiones/0127_fallos_integracion.sql` (a mano, con aprobación y respaldo). Los eventos `en_revision` hay que devolverlos a `pendiente` antes de revertir.

## Pendiente
Aún no hay un proceso residente que invoque `procesar_con_alertas` para cada integración real; hoy lo usan las pruebas y los scripts. Se conecta cuando exista un contrato real de cada integración.
