// Reglas de presentación de la pantalla de bodega. No calculan stock ni costos:
// eso lo decide el servicio. Solo validan lo que la persona escribe antes de enviarlo
// y traducen fechas y cantidades a texto.

const UNIDADES = { g: 'g', ml: 'ml', u: 'u', porcion: 'porc.' }

function numero(v) {
  if (v === '' || v === null || v === undefined) return 0
  const n = Number(String(v).replace(',', '.'))
  return Number.isFinite(n) ? n : NaN
}

/** Valida una línea de recepción. Devuelve la lista de problemas (vacía si está bien). */
export function problemasLinea(l) {
  const p = []
  if (!l.insumo_id) p.push('Elige el insumo.')
  const recibida = numero(l.recibida)
  const rechazada = numero(l.rechazada)
  const cuarentena = numero(l.cuarentena)
  const factor = l.factor === '' || l.factor === undefined ? 1 : numero(l.factor)
  if ([recibida, rechazada, cuarentena, factor].some(Number.isNaN)) p.push('Hay un número mal escrito.')
  else {
    if (recibida <= 0) p.push('La cantidad recibida debe ser mayor que cero.')
    if (rechazada < 0 || cuarentena < 0) p.push('Rechazo y cuarentena no pueden ser negativos.')
    if (rechazada + cuarentena > recibida) p.push('Rechazo más cuarentena no puede superar lo recibido.')
    if (factor <= 0) p.push('El factor debe ser mayor que cero.')
    if ((rechazada > 0 || cuarentena > 0) && !(l.motivo || '').trim()) p.push('Rechazar o apartar exige escribir el motivo.')
  }
  if (l.costo_unitario_clp !== '' && l.costo_unitario_clp !== undefined && !(numero(l.costo_unitario_clp) >= 0)) {
    p.push('El costo debe ser un número mayor o igual a cero.')
  }
  return p
}

/** Arma el cuerpo para el servicio: solo campos con valor; el costo vacío queda fuera (desconocido, nunca cero). */
export function cuerpoLinea(l) {
  const c = { insumo_id: l.insumo_id, recibida: numero(l.recibida) }
  for (const k of ['rechazada', 'cuarentena', 'factor']) if (l[k] !== '' && l[k] !== undefined) c[k] = numero(l[k])
  for (const k of ['motivo', 'vencimiento', 'lote_proveedor', 'ubicacion_id']) if ((l[k] || '').trim()) c[k] = l[k].trim()
  if (l.costo_unitario_clp !== '' && l.costo_unitario_clp !== undefined) c.costo_unitario_clp = numero(l.costo_unitario_clp)
  return c
}

export function lineaVacia() {
  return { insumo_id: '', recibida: '', rechazada: '', cuarentena: '', factor: '', motivo: '', vencimiento: '', lote_proveedor: '', costo_unitario_clp: '', ubicacion_id: '' }
}

export function cantidad(v, unidad) {
  const n = Number(v)
  if (!Number.isFinite(n)) return '—'
  return `${n.toLocaleString('es-CL', { maximumFractionDigits: 2 })} ${UNIDADES[unidad] || unidad || ''}`.trim()
}

/** Cantidad escrita por la persona (acepta coma decimal). null si no es un número mayor que cero. */
export function cantidadPositiva(v) {
  const n = numero(v)
  return Number.isFinite(n) && n > 0 ? n : null
}

/** Nombre simple de cada movimiento del inventario. */
export const NOMBRE_MOVIMIENTO = {
  inventario_inicial: 'Inventario inicial', recepcion: 'Llegó una compra', liberacion_cuarentena: 'Cuarentena liberada',
  traslado: 'Traslado', venta: 'Venta', entrega_virtual: 'Entrega a cuenta virtual', guia_emitida: 'Guía de crédito',
  merma: 'Merma o baja', ajuste: 'Ajuste por conteo', reclamo: 'Reclamo', correccion: 'Corrección de lo recibido',
}

const MIN_MOTIVO = 10

/** Período de un reporte: 'dia' con AAAA-MM-DD, 'mes' con AAAA-MM; si falta, los últimos 30 días (null). */
export function rangoPeriodo(tipo, valor) {
  if (tipo === 'dia' && /^\d{4}-\d{2}-\d{2}$/.test(valor || '')) return { desde: valor, hasta: valor }
  const m = /^(\d{4})-(\d{2})$/.exec(valor || '')
  if (tipo === 'mes' && m) {
    const ultimo = new Date(Date.UTC(Number(m[1]), Number(m[2]), 0)).getUTCDate()
    return { desde: `${valor}-01`, hasta: `${valor}-${String(ultimo).padStart(2, '0')}` }
  }
  return null
}

/** RF-071: por qué todavía no se puede corregir lo recibido (o null si se puede). */
export function problemaCorreccionCantidad({ nueva, actual, motivo }) {
  const n = numero(nueva)
  if (String(nueva ?? '').trim() === '' || !Number.isFinite(n) || n < 0) return 'Escribe la cantidad correcta (puede ser 0).'
  if (n === Number(actual)) return 'Esa ya es la cantidad anotada.'
  if ((motivo || '').trim().length < MIN_MOTIVO) return `Escribe el motivo, con al menos ${MIN_MOTIVO} letras.`
  return null
}

/** RF-071: el importe reconocido de una factura solo baja, en pesos enteros, con motivo. */
export function problemaCorreccionImporte({ nuevo, reconocido, motivo }) {
  const texto = String(nuevo ?? '').trim()
  if (!/^\$?\s*[\d.]+$/.test(texto)) return 'Escribe el monto en pesos, sin decimales.'
  const monto = Number(texto.replace(/\D/g, ''))
  if (monto >= Number(reconocido)) return 'Solo se puede rebajar: escribe un monto menor al que se reconoce hoy.'
  if ((motivo || '').trim().length < MIN_MOTIVO) return `Escribe el motivo, con al menos ${MIN_MOTIVO} letras.`
  return null
}

/** Saldo de un insumo en sus ubicaciones de un tipo ('almacen' = bodega, 'operativa' = cocina), sumadas. */
export function enUbicacion(producto, tipo) {
  const lugares = (producto.ubicaciones || []).filter((u) => u.tipo === tipo)
  return { saldo: lugares.reduce((s, u) => s + Number(u.saldo), 0), disponible: lugares.reduce((s, u) => s + Number(u.disponible), 0) }
}

/** Mes del informe: el actual (o el anterior, si `actual` es falso). */
export function mesAnterior(hoy = new Date(), actual = false) {
  const d = new Date(hoy.getFullYear(), hoy.getMonth() - (actual ? 0 : 1), 1)
  return { anio: d.getFullYear(), mes: d.getMonth() + 1 }
}

/** Líneas de recepción a partir de un pedido al encargado de compras. */
export function lineasDePedido(pedido) {
  return pedido.lineas.map((l) => ({
    ...lineaVacia(), insumo_id: l.insumo_id, recibida: String(Number(l.cantidad)),
    factor: l.factor === null || l.factor === undefined ? '' : String(Number(l.factor)),
  }))
}

/** Días entre hoy y una fecha ISO (AAAA-MM-DD), en fechas de calendario. */
export function diasHasta(fechaIso, hoy = new Date()) {
  if (!fechaIso) return null
  const [a, m, d] = fechaIso.split('-').map(Number)
  const objetivo = Date.UTC(a, m - 1, d)
  const base = Date.UTC(hoy.getFullYear(), hoy.getMonth(), hoy.getDate())
  return Math.round((objetivo - base) / 86400000)
}

export function avisoVencimiento(fechaIso, hoy = new Date()) {
  const d = diasHasta(fechaIso, hoy)
  if (d === null) return ''
  if (d < 0) return 'vencido'
  if (d === 0) return 'vence hoy'
  if (d <= 2) return `vence en ${d} día${d === 1 ? '' : 's'}`
  return ''
}

function isoLocal(d) {
  const p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

/** Período por defecto del registro de temperaturas: los últimos 7 días, hoy incluido. */
export function periodoInicial(hoy = new Date()) {
  const desde = new Date(hoy.getFullYear(), hoy.getMonth(), hoy.getDate() - 6)
  return { desde: isoLocal(desde), hasta: isoLocal(hoy) }
}

/** Líneas de una orden o factura: insumo elegido, cantidad mayor que cero y precio válido (vacío = sin precio pactado). */
export function lineasCompraValidas(lineas, { precioObligatorio = false } = {}) {
  if (!lineas.length) return false
  return lineas.every((l) => {
    const q = Number(String(l.cantidad).replace(',', '.'))
    const vacio = l.precio_unitario_clp === '' || l.precio_unitario_clp === undefined
    const p = Number(String(l.precio_unitario_clp).replace(',', '.'))
    return l.insumo_id && l.cantidad !== '' && q > 0 && (vacio ? !precioObligatorio : p >= 0)
  })
}

/** Monto en pesos para un reclamo o una nota de crédito: entero mayor que cero (acepta puntos de miles). Si no, null. */
export function montoPesos(texto) {
  const limpio = String(texto ?? '').trim().replace(/\.(?=\d{3}(\D|$))/g, '')
  if (!/^\d+$/.test(limpio)) return null
  const n = Number(limpio)
  return n > 0 && Number.isSafeInteger(n) ? n : null
}

/** El reclamo o la nota de crédito no pueden pasar lo que queda por pagar; un saldo desconocido no limita. */
export function excedeSaldo(monto, saldo) {
  return monto !== null && saldo !== null && saldo !== undefined && monto > Number(saldo)
}

/** Qué falta para anotar un pago a un proveedor. `aplicaciones`: [{ monto_clp, maximo }] por factura. */
export function problemasPago({ comprobante, monto, aplicaciones }) {
  const p = []
  if (comprobante.trim().length < 3) p.push('Escribe el número de comprobante.')
  if (aplicaciones.some((a) => a.monto_clp === null)) p.push('Hay un monto de factura mal escrito.')
  else if (aplicaciones.some((a) => a.monto_clp > a.maximo)) p.push('Una factura recibe más de lo que se debe.')
  if (monto === null) p.push('Indica cuánto se pagó.')
  else if (aplicaciones.reduce((s, a) => s + (a.monto_clp || 0), 0) > monto) p.push('Lo repartido entre las facturas supera lo pagado.')
  return p
}

/** Factor de unidad de un ítem facturado (unidades de compra que trae una unidad facturada): número mayor que cero o null. */
export function factorValido(texto) {
  const limpio = String(texto ?? '').trim().replace(',', '.')
  if (!/^\d+(\.\d+)?$/.test(limpio)) return null
  const n = Number(limpio)
  return n > 0 ? n : null
}

/** Líneas de una solicitud de compra: al menos una, insumo elegido, cantidad mayor que cero y sin insumos repetidos. */
export function lineasSolicitudValidas(lineas) {
  if (!lineas.length) return false
  const ids = lineas.map((l) => l.insumo_id)
  if (new Set(ids).size !== ids.length) return false
  return lineas.every((l) => l.insumo_id && Number(String(l.cantidad).replace(',', '.')) > 0)
}

// RF-075: precios por litro, kilo o unidad, que es como se miran en el comercio (el insumo se lleva en ml y g).
const ESCALA = { ml: [1000, 'L'], g: [1000, 'kg'] }

/** Precio neto por unidad del insumo (ml, g, u) llevado a la unidad de góndola: 1,25 por ml → { valor: 1250, unidad: 'L' }. */
export function precioVisible(neto, unidad) {
  if (neto === null || neto === undefined || neto === '') return null
  const [veces, nombre] = ESCALA[unidad] || [1, UNIDADES[unidad] || unidad]
  return { valor: Math.round(Number(neto) * veces), unidad: nombre }
}

/** Contenido escrito en L, kg o unidades, llevado a la unidad del insumo (1,5 L → 1500 ml). */
export function contenidoInsumo(texto, unidad) {
  const n = numero(texto)
  if (!(n > 0)) return null
  return (ESCALA[unidad] ? n * ESCALA[unidad][0] : n)
}

/** Problemas de una referencia de mercado o cotización antes de enviarla. */
export function problemaPrecio({ insumo, precio, contenido, comercio, producto, fecha, hoy }) {
  if (!insumo) return 'Elige el insumo.'
  if (comercio !== undefined && !(comercio || '').trim()) return 'Escribe el comercio.'
  if (producto !== undefined && !(producto || '').trim()) return 'Escribe el producto, con su marca y formato.'
  if (!(numero(precio) > 0)) return 'El precio debe ser mayor que cero.'
  if (!(numero(contenido) > 0)) return 'Indica cuánto trae (por ejemplo 1 L o 0,9 L).'
  if (!fecha) return 'Indica la fecha.'
  if (hoy && fecha > hoy) return 'La fecha no puede ser futura.'
  return ''
}

// VT-07 (Gerencia, 2026-12-14): rangos sugeridos por tipo de alimento, sacados de la carta y del Reglamento Sanitario de
// los Alimentos (DS 977/96). Gerencia los confirmó «por el momento» el 2026-12-14: si cambian, se edita solo esta tabla.
export const TIPOS_TEMPERATURA = [
  { id: 'refrigerado', nombre: 'Refrigerados: lácteos, quesos, jamón, pollo, hummus, salsas, ensaladas y sándwiches armados', minimo: 0, maximo: 5 },
  { id: 'pasteleria', nombre: 'Pastelería con crema o relleno: cheesecake, tortas, pies, dulces con crema árabe', minimo: 0, maximo: 5 },
  { id: 'crudos', nombre: 'Carnes, pollo y huevos crudos', minimo: 0, maximo: 5 },
  { id: 'congelado', nombre: 'Congelados: helados, carnes y croquetas congeladas', minimo: -30, maximo: -18 },
  { id: 'caliente', nombre: 'Comida caliente en espera: shakshuka, carne, falafel', minimo: 65, maximo: 100 },
]

/** Rango sugerido para un tipo de alimento, o null si no se eligió. */
export function rangoTemperatura(tipo) {
  const t = TIPOS_TEMPERATURA.find((x) => x.id === tipo)
  return t ? { minimo_c: String(t.minimo), maximo_c: String(t.maximo) } : null
}

// ------------------------------------------------------------------ encargos versionados (RF-076, ADR-0021)
/** «Leche: 10 → 12 · Encargado de compras → Verdulería», para mostrar una revisión. Las cantidades son unidades de compra. */
export function textoCambio(c) {
  const partes = []
  if (c.cantidad) partes.push(`${c.cantidad[0]} → ${c.cantidad[1]}`)
  if (c.destino) partes.push(`${c.destino[0]} → ${c.destino[1]}`)
  return `${c.insumo}: ${partes.join(' · ')}`
}

/** Edición inicial de un encargo: cantidad y destino actuales de cada línea ('' = encargado de compras). */
export function edicionEncargo(encargo) {
  return Object.fromEntries(encargo.lineas.map((l) => [l.insumo_id, { cantidad: String(Number(l.cantidad)), destino: encargo.proveedor_id || '' }]))
}

/** Cuerpo para el servicio y lo que falta corregir antes de enviarlo. */
export function revisionEncargo(encargo, edicion, motivo) {
  const problemas = []
  const lineas = encargo.lineas.map((l) => {
    const e = edicion[l.insumo_id] || {}
    const cantidad = Number(String(e.cantidad ?? '').replace(',', '.'))
    if (!Number.isFinite(cantidad) || cantidad <= 0) problemas.push(`${l.insumo}: la cantidad debe ser mayor que cero.`)
    return { insumo_id: l.insumo_id, cantidad, ...(e.destino ? { proveedor_id: e.destino } : {}) }
  })
  const cambia = encargo.lineas.some((l, n) => Number(l.cantidad) !== lineas[n].cantidad || (encargo.proveedor_id || '') !== (lineas[n].proveedor_id || ''))
  if (!cambia) problemas.push('No hay cambios: cambia una cantidad o un proveedor.')
  if ((motivo || '').trim().length < 5) problemas.push('Explica el cambio (mínimo 5 caracteres).')
  return { cuerpo: { lineas, motivo: (motivo || '').trim(), version_esperada: encargo.version }, problemas }
}

/** Mensaje del pedido para el proveedor directo (ADR-0022): lo revisa y lo envía una persona. Cantidades en unidades de compra. */
export function textoPedidoProveedor(encargo, local) {
  const lineas = encargo.lineas.map((l) => `- ${l.insumo}: ${Number(l.cantidad).toLocaleString('es-CL')}`)
  const version = encargo.version > 1 ? ` (versión ${encargo.version}, reemplaza la anterior)` : ''
  return [`Hola, somos Cafetería Fadwa${local ? `, local ${local}` : ''}. Queremos hacer este pedido${version}:`, ...lineas, 'Gracias.'].join('\n')
}

/** Abre WhatsApp con el mensaje escrito; no envía nada. `numero`: solo dígitos, con el código del país. */
export function enlaceWhatsapp(numero, texto) {
  return `https://wa.me/${String(numero).replace(/\D/g, '')}?text=${encodeURIComponent(texto)}`
}

/** Lo que falta para guardar cómo se le pide a un proveedor; null si está bien. Sin canal, se borra. */
export function problemaPedidoProveedor({ canal, sitio, whatsapp }) {
  if (canal === 'web' && !/^https:\/\/[^\s/]+\.\S+$/.test((sitio || '').trim())) return 'La página debe empezar con https://'
  if (canal === 'whatsapp') {
    const digitos = (whatsapp || '').replace(/\D/g, '')
    if (!/^[1-9]\d{7,14}$/.test(digitos)) return 'Escribe el número con el código del país, por ejemplo +56 9 1234 5678'
  }
  return null
}
