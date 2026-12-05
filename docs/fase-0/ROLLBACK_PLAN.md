# Plan de rollback

No hay despliegue Fadwa nuevo que revertir. Este plan fija cómo se vuelve atrás cuando exista, y cómo no se toca lo que ya está en producción.

## Producción actual

| Sistema | Cómo se conserva |
|---|---|
| `www.cafeteriafadwa.com` en Railway | No se cambia el CNAME ni el servicio `nsqyoaql` |
| Hotel Herencia en Vercel y Railway | No se hace push a `plataforma-salman-herencia-oficial` para este trabajo |
| Documentos v1.1 | La carpeta original no se reescribe. Los diagnósticos viven en `fase-0/` |

Si en el futuro el CNAME de `www` pasa a Vercel, el rollback es devolver el CNAME a `nsqyoaql.up.railway.app` y comprobar `GET /api/menu` contra el hash de la revisión que estaba publicada antes del corte. Ese hash de referencia, del 2026-12-02, es `dcf32b035eeab6bed04ef73b09f183c47741da7c6818b95406d4a3a8f43313b7`. La carta habrá cambiado para entonces: el hash de corte se toma el mismo día del cambio, no se reutiliza este.

## Plataforma, cuando tenga base

- Cada migración es reversible o viene con un script de compensación revisado en el mismo PR.
- Una publicación de catálogo guarda la revisión anterior. Si la publicación falla, la revisión vigente no cambia.
- Un precio ya cobrado no se reescribe al revertir la carta.
- El worker de inteligencia no tiene una escritura que revertir sobre precios. Si se apaga, las recomendaciones dejan de generarse y las ya aprobadas siguen en el expediente.

## Esta carpeta de trabajo

Borrar `repos/fadwa-landing` o `repos/fadwa-platform` no afecta producción: no tienen remoto. `fase-0/evidencia/` es una copia de lectura del sitio público.
