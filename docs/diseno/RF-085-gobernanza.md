# RF-085: gobernanza de fuentes e IA

Estado: simulación en memoria. Criterio: SDD-14, CA-14.10. No recolecta nada ni llama a un proveedor; el worker `workers/market-intelligence/` sigue sin recolectar.

| Regla | Prueba |
|---|---|
| Fuente pendiente, vencida o sin licencia comercial no se recolecta | `AltaYAprobacionTest`, `CuotasYRetencionTest` |
| Quien registra no aprueba | `test_quien_registra_no_aprueba` |
| Sin perfiles personales, sin Osintgram, sin duplicados | `test_perfil_personal_duplicado...` |
| Texto que ordena revelar secretos se guarda como dato y se marca | `ContenidoNoConfiableTest` |
| Salida de IA fuera de esquema se rechaza | `SalidaDeIATest` |
| Cuota diaria y presupuesto mensual por fuente | `test_cuota_diaria...` |
| Revocar suspende, borra contenido y conserva hash y fecha | `test_revocar...` |
| Retención por fuente | `test_retencion...` |
| El agente no escribe en el POS | `test_agente_no_puede_escribir...` |
| Precio o campaña los decide Gerencia, no quien propone | `test_cambio_de_precio...` |
| Auditoría solo se agrega | `test_auditoria_no_se_altera...` |

Límites: la detección de texto sospechoso es por patrones y no es una defensa completa; la defensa real es no ejecutar nunca contenido externo. Sin base, sin RBAC real (los roles son parámetros), sin secretos ni proveedor de IA.
