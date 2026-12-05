# RF-001 · Perímetro empresarial: contrato y diseño

Criterio: SDD-19 CA-19.01 — «Crear cinco sociedades y dos unidades de Herencia; una sociedad sin POS usa Compras.»
Dependencia: DA-03 (propiedad del maestro de sociedades). Decisiones: ADR-002 (integración con el CORE) y ADR-003 (propiedad de los datos).
Estado: **simulado**. No hay integración con el CORE; ningún dato es real.

## Qué decide este diseño

1. **Platform no es el maestro de sociedades.** Las tablas `sociedades` y `unidades` (migración `0101`) son la *proyección* del CORE. Cada fila lleva `origen` (`simulador` | `core`) para que nunca se confunda un dato sintético con uno real.
2. **Puerto + simulador** (`servicio/core_perimetro.py`), según ADR-002. `PERIMETRO_MODO=simulado` (por defecto) usa datos sintéticos; `core` es el contrato real, que no existe → **503 «no configurado»** (regla de `AGENTS.md`). Cualquier valor desconocido cae a `simulado`, nunca a `core`.
3. **No se llama a Herencia ni se leen sus tablas.** Ninguna URL ni cliente HTTP hacia el hotel.
4. **Regla de compras** (`servicio/perimetro.py`): una unidad con POS compra por el flujo del POS; una sociedad compra por **POS** si alguna unidad activa tiene POS, y por **Compras** si ninguna lo tiene o si no tiene unidades.
5. **Visibilidad.** Administración y dueño ven todo el perímetro; el resto (caja) solo su sociedad (la de su sesión). Crear o sembrar exige administración y solo existe en modo simulado.

## Escenario simulado (datos sintéticos)

| Sociedad | Unidades | Ruta de compras |
|---|---|---|
| Herencia (simulada) SpA | Hotel (simulado), Cafetería (simulada) — ambas con POS | POS |
| Fadwa (simulada) SpA | Cafetería Fadwa (simulada), con POS | POS |
| Inmobiliaria (simulada) SpA | Administración (simulada), sin POS | **Compras** |
| Constructora (simulada) SpA | Obra (simulada), sin POS | **Compras** |
| Holding (simulado) SpA | — | **Compras** |

Los RUT son sintéticos (con dígito verificador válido) y los nombres dicen «simulada». Un RUT sintético podría coincidir por azar con uno real: no se usa en ningún documento ni se envía a ningún tercero.

## Contrato

| Ruta | Rol | Respuesta |
|---|---|---|
| `GET /perimetro/estado` | administración, dueño, caja | `{modo, integrado:false, detalle}` |
| `GET /perimetro` | administración y dueño: todo; caja: su sociedad | `{modo, integrado, detalle, sociedades:[{id, rut, razon_social, origen, ruta_compras, unidades:[{id, nombre, tiene_pos, ruta_compras}]}]}` |
| `POST /perimetro/simulador/sembrar` | administración | `{sociedades_nuevas, unidades_nuevas}` (idempotente) |
| `POST /perimetro/sociedades` `{id, rut, razon_social}` | administración | 201 · 422 formato/RUT · 409 id o RUT repetidos |
| `POST /perimetro/sociedades/{id}/unidades` `{nombre, tiene_pos}` | administración | 201 · 404 sociedad · 409 nombre repetido · 422 |

Con `PERIMETRO_MODO=core`: todas devuelven 503. `/readiness` incluye `perimetro: simulado`.

## Datos y reversión

`sociedades(id, rut UNIQUE, razon_social, activa, origen, creado_en)` y `unidades(id, sociedad_id FK, nombre, tiene_pos, activa, origen, UNIQUE(sociedad_id, nombre))`; las restricciones viven también en la base. Reversión: `DROP TABLE unidades; DROP TABLE sociedades;` (comentada en la migración). Cada alta y cada siembra quedan en `auditoria`.

## Hallazgos de la base que condicionan lo que sigue

- **RF-002 (aislamiento).** `comun.requerir_sesion` mantiene un invariante de empresa fija heredado del hotel: una sesión cuya `empresa_id` no es la del servicio se niega («empresa ajena»). Mientras exista, esta plataforma sirve **una** sociedad por despliegue; el perímetro de varias sociedades se puede *consultar*, pero operar sobre varias exige cambiar ese invariante y agregar `empresa_id` a las tablas que hoy no lo tienen (por ejemplo `productos` y `movimientos_stock`). Es el trabajo de RF-002.
- **Rol del dueño.** En lecturas, el dueño llega con el rol elevado a `admin_hotel`. Las rutas nuevas lo contemplan; al redefinir los roles de Fadwa conviene sustituir esta elevación por una regla explícita.

## Límites

Simulación, no integración (VT-04, VT-05 y DA-03 siguen abiertos). No cubre la membresía usuario-sociedad-sucursal (RF-060), la edición ni la baja de sociedades y unidades, ni sincronización con el CORE. No modela sucursales distintas de las unidades.
