# Inteligencia de negocio: historias de usuario

Qué debe resolver la inteligencia de negocio de Fadwa sobre competidores y otras tiendas (fuentes abiertas y comerciales).

Límites vigentes: Límites (RF-085 / DECISION_LOG 2026-12-18): solo negocios y fuentes abiertas; fuente aprobada por otra persona y con licencia comercial; sin perfiles personales ni seguimiento de individuos; no se guardan ubicaciones de personas, listas de seguidores ni identidades de quienes comentan; una recomendación no cambia precios (AGENTS.md).

## IN-01 Frecuencia de publicación de un competidor por día y hora

Como responsable comercial, quiero ver cuándo publica un competidor (día de la semana y hora) para decidir cuándo publicar yo.

- Entrada: una fuente de cuenta comercial aprobada.
- Salida: matriz día × hora (zona horaria de la tienda) con conteo y porcentaje, y los 3 mejores tramos.
- Usa solo la fecha de publicación de cada ítem recolectado; mínimo 20 publicaciones o se indica 'muestra insuficiente'.
- Se recalcula sin duplicar publicaciones (deduplicación por hash).

Estado: Pendiente. Base: `osintgram_experimental` guarda la fecha de cada publicación.

## IN-02 Hashtags principales de un competidor

Como responsable comercial, quiero los 10 hashtags más usados por un competidor para entender sus temas y campañas.

- Salida: top 10 hashtags con conteo, primera y última aparición, y variación contra el período anterior.
- Se extraen del texto de las publicaciones recolectadas; hashtags en mayúsculas o minúsculas cuentan como uno.
- Se puede filtrar por competidor, zona, categoría y rango de fechas.

Estado: Pendiente.

## IN-03 Interacción y conversación agregadas, sin identificar personas

Como responsable comercial, quiero saber qué publicaciones de la competencia generan más interacción y de qué hablan los comentarios, sin ver quién comenta.

- Salida: publicaciones ordenadas por interacción, y temas más frecuentes en los comentarios (conteos agregados).
- No se almacenan ni muestran nombres o cuentas de quienes comentan; solo conteos y temas.
- Si la fuente solo entrega el total de comentarios, se informa ese total.

Estado: Pendiente. Reemplaza 'cuentas que más comentan' por agregados: identificar personas queda fuera por RF-085.

## IN-04 Contacto comercial público de la competencia

Como responsable comercial, quiero el contacto público de un negocio (sitio web, correo comercial, teléfono comercial, dirección y horario) para tener su ficha completa.

- Solo cuentas de negocio aprobadas; se extrae de la biografía o ficha comercial publicada.
- Se guarda únicamente contacto del negocio; si el dato parece personal se descarta y se marca para revisión.
- Resumen por competidor con la fecha de captura y la fuente.

Estado: Pendiente.

## IN-05 Precios y ofertas de la competencia con historia

Como responsable comercial, quiero comparar precios y promociones de cada tienda en el tiempo para ajustar mi oferta.

- Entrada: fuentes `web_publica`, `api_oficial` o carga manual aprobadas.
- Salida: por producto equivalente, precio actual, variación y promociones vigentes.
- Comparación con la carta de Fadwa solo informativa: no cambia precios.
- Cada dato muestra fuente, fecha y confianza.

Estado: Parcial. Recolección `web_publica` y señales de precio implementadas (RF-077, migraciones 0142 y 0143); falta la vista comparativa.

## IN-06 Descubrimiento de competidores y tiendas por zona y categoría

Como responsable comercial, quiero que el sistema encuentre competidores y otras tiendas en cualquier zona o país para no cargarlos a mano.

- Entrada: categoría y zona (barrio, ciudad, región o país).
- Registra los negocios con nombre comercial y su sitio web como fuente pendiente de aprobación.
- No duplica; informa encontrados, nuevos, duplicados y fuentes pendientes.

Estado: Implementada: `POST /cafeteria/mercado/descubrir` (OpenStreetMap). Falta pantalla en /gestion y paginación para zonas grandes.

## IN-07 Alertas de promociones y cambios de precio de la competencia

Como responsable comercial, quiero recibir un aviso cuando un competidor publica una promoción nueva o cambia un precio.

- Detecta nuevas ofertas o variaciones mayores a un umbral configurable entre dos recolecciones.
- El aviso incluye competidor, producto, valor anterior, valor nuevo y enlace de la fuente.
- Un fallo del conector no afecta al POS.

Estado: Pendiente.

## IN-08 Informe de inteligencia por competidor

Como gerente, quiero un informe de una página por competidor con precios, ofertas, actividad y contacto para decidir.

- Reúne IN-01 a IN-05 con fecha de corte y calidad de cada dato.
- Exportable y con la lista de fuentes usadas y su estado de aprobación.
- Marca claramente datos sin licencia vigente o caducados.

Estado: Pendiente.

## IN-09 Salud, cuotas y costo de las fuentes

Como administrador, quiero ver el estado de cada fuente (vigencia, cuota diaria, presupuesto, último error) para controlar costo y cumplimiento.

- Lista de fuentes con estado, última recolección, ítems nuevos, costo del mes y bloqueos (429, 401, 403).
- Alerta antes de agotar la cuota o presupuesto, y cuando falta aprobación o vence la licencia.

Estado: Parcial. Cuotas, presupuesto y suspensión implementados; falta el panel.

## Issues en GitHub

- #198 IN-01 Frecuencia de publicación de un competidor por día y hora
- #199 IN-02 Hashtags principales de un competidor
- #200 IN-03 Interacción y conversación agregadas, sin identificar personas
- #201 IN-04 Contacto comercial público de la competencia
- #202 IN-05 Precios y ofertas de la competencia con historia
- #203 IN-06 Descubrimiento de competidores y tiendas por zona y categoría
- #204 IN-07 Alertas de promociones y cambios de precio de la competencia
- #205 IN-08 Informe de inteligencia por competidor
- #206 IN-09 Salud, cuotas y costo de las fuentes
