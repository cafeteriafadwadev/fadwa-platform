# RF-002 · Aislamiento entre empresas: contrato y diseño

Criterio: SDD-19 CA-19.02 — «Folio interno igual en dos empresas conserva separación; ID directo ajeno devuelve denegación.» Evidencia: «Prueba API, exportación y adjunto.»
Dependencias: RF-001 (perímetro), DA-03. Estado: **solo diseño**; la implementación va por etapas (ver abajo).

## Estado real de la base (medido el 3 de diciembre de 2026)

La base de Herencia es de **empresa fija**: un despliegue, una empresa. `comun.requerir_sesion` niega cualquier sesión cuya `empresa_id` no sea la del servicio («empresa ajena»), y el propio código lo dice: *«Antes de multiempresa el invariante vive aquí, no en cada consulta»*. Por eso casi ninguna consulta filtra por empresa.

| Medición | Resultado |
|---|---|
| Tablas del esquema recortado | 27 |
| Con `empresa_id` | 11 (`usuarios`, `sesiones`, `claves_idempotencia`, `fidelizacion_reglas`, conciliación, cierres, cambios de rol…) |
| **Sin `empresa_id`** | **16**; de ellas son datos de negocio de una empresa: `productos`, `movimientos_stock`, `core_bodegas`, `core_stock_bodega`, `importaciones_productos`, `archivos_documentos`, `documentos_proveedor`, `equivalencias_proveedor`, `cuentas_por_pagar`, `cxp_movimientos`, `auditoria`, `ajustes_plataforma` (la tasa de IVA) |
| Globales por naturaleza | `roles_catalogo`, `schema_migrations`, `sociedades`, `unidades` |
| Sentencias SQL sobre tablas sin empresa | ~90 (`productos` 16, `documentos_proveedor` 15, `core_stock_bodega` 8, `cuentas_por_pagar` 7, `equivalencias_proveedor` 6…) |
| Referencias a `empresa_id` en los módulos | `productos.py` 0 · `facturas_proveedor.py` 0 · `notas_credito_proveedor.py` 0 (sí: `seguridad.py` 34, `conciliacion_bancaria.py` 39, `idempotencia.py` 11) |
| Unicidad global que choca entre empresas | `productos.codigo`, folio de documento de proveedor, `core_bodegas.codigo` |

Conclusión: con dos empresas en el mismo despliegue, hoy un `producto_id` de la empresa B **sí** se leería desde la A. Esa es la brecha que cierra RF-002.

## Diseño

1. **Control principal: alcance explícito en cada consulta.** Toda tabla de negocio recibe `empresa_id TEXT NOT NULL`; toda función del dominio recibe la empresa de la sesión y filtra con `AND empresa_id = %s`. Un id ajeno responde **igual que uno inexistente** (404/403 sin revelar que existe).
2. **Unicidad por empresa.** `UNIQUE (empresa_id, codigo)` en productos y bodegas; `UNIQUE (empresa_id, emisor_rut, tipo_dte, folio)` en documentos. Así el mismo folio o código en dos empresas conviven separados (el caso de la ficha).
3. **Migración con respaldo de datos.** Se agrega la columna, se rellena con la empresa del despliegue (en bases vacías no hay nada que rellenar) y recién entonces se declara `NOT NULL` y las nuevas claves únicas. Cada migración documenta su reversión.
4. **Se reemplaza el invariante de empresa fija** por una regla de membresía: la sesión pertenece a una sociedad del perímetro (RF-001) y solo opera sobre ella; administración de grupo y dueño tienen alcance de lectura de grupo, sin escribir en otra sociedad (RF-060 define los permisos finos).
5. **Adjuntos y exportaciones** se filtran por empresa igual que las consultas: el archivo de un documento ajeno no se entrega (CA-19.02 pide probar API, exportación y adjunto).
6. **Refuerzo opcional: Row Level Security.** Una política `empresa_id = current_setting('app.empresa_id')` agrega una segunda barrera, **pero no es el control principal**: el rol con que se conecta Railway suele ser superusuario y el superusuario ignora RLS. Solo se considera si la plataforma usa un rol de aplicación sin ese privilegio.

## Etapas (en este orden; cada una verde antes de la siguiente)

| Etapa | Qué | Por qué en este orden |
|---|---|---|
| **0** | Portar a esta plataforma la red de seguridad: las pruebas originales de productos y stock, facturas y notas de proveedor, importación, idempotencia, auditoría, aislamiento de roles y conciliación (~90, en 9 archivos), cambiando el prefijo `/hotel/…` y quitando lo del hotel | Hoy esos módulos no tienen pruebas aquí; tocar 90 consultas sin ellas es temerario |
| 1 | `empresa_id` y unicidad por empresa en productos, movimientos, bodegas y stock; pruebas de aislamiento de CA-19.02 | Es el caso central de la ficha y el módulo más simple |
| 2 | Compras: documentos, equivalencias, archivos adjuntos, cuentas por pagar | Depende de 1 (los documentos mueven stock) |
| 3 | Auditoría, ajustes (IVA por empresa) y conciliación | Cierra las tablas restantes |
| 4 | Quitar el invariante de empresa fija y validar la membresía contra el perímetro | Solo seguro cuando las tablas ya filtran |

## Riesgos

- Se modifica el núcleo heredado: sin la Etapa 0 un error de filtro pasaría sin que nada lo detecte.
- Un `WHERE empresa_id` olvidado en una sola consulta reabre la fuga. Mitigación: pruebas de aislamiento por módulo con dos empresas, y una prueba que recorre las sentencias SQL del código buscando tablas con `empresa_id` consultadas sin filtro.
- Migrar datos existentes: hoy no hay datos de producción en esta plataforma; el relleno se probará con datos sintéticos.

## Fuera de alcance

Permisos finos por sucursal, adjunto y exportación (RF-060); trazabilidad (RF-061); continuidad y recuperación (RF-062); la fuente del perímetro real (DA-03).
