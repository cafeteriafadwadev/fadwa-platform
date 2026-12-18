// Validaciones y etiquetas de la pantalla de Gestión (RF-005, RF-051, RF-053, RF-063, RF-075..085).
// El front nunca calcula totales, márgenes ni saldos: solo valida la forma antes de llamar al servicio.

export function enteroPositivo(texto, permitirCero = false) {
  const limpio = String(texto ?? '').trim().replace(/\./g, '')
  if (!/^\d+$/.test(limpio)) return null
  const n = Number(limpio)
  if (!Number.isSafeInteger(n) || (!permitirCero && n === 0)) return null
  return n
}

export function decimalEnRango(texto, min, max, exclusivoMin = false, exclusivoMax = false) {
  const limpio = String(texto ?? '').trim().replace(',', '.')
  if (!limpio || !/^-?\d+(\.\d+)?$/.test(limpio)) return null
  const n = Number(limpio)
  if (!Number.isFinite(n)) return null
  if (exclusivoMin ? n <= min : n < min) return null
  if (exclusivoMax ? n >= max : n > max) return null
  return n
}

export function simulacionValida({ precio1, unidades1, precio2, unidades2, costo = '', benchmark = '' }) {
  if (enteroPositivo(precio1) === null || enteroPositivo(unidades1, true) === null) return false
  if (enteroPositivo(precio2) === null || enteroPositivo(unidades2, true) === null) return false
  if (String(costo).trim() !== '' && enteroPositivo(costo, true) === null) return false
  if (String(benchmark).trim() !== '' && enteroPositivo(benchmark) === null) return false
  return true
}

export function promocionValida({ producto_id, descuento, demanda = '0', incremento = '0' }) {
  if (!String(producto_id ?? '').trim()) return false
  if (decimalEnRango(descuento, 0, 100, true, true) === null) return false
  if (decimalEnRango(demanda, 0, 100_000) === null) return false
  if (decimalEnRango(incremento, 0, 1000) === null) return false
  return true
}

export function necesidadFinanciamientoValida({ titulo, monto, motivo }) {
  return String(titulo ?? '').trim().length >= 1
    && enteroPositivo(monto) !== null
    && String(motivo ?? '').trim().length >= 1
}

export function ofertaFinanciamientoValida({ entidad, monto, plazo, tasaBps, vigenteHasta }) {
  const p = enteroPositivo(plazo)
  const t = enteroPositivo(tasaBps, true)
  return String(entidad ?? '').trim().length >= 1
    && enteroPositivo(monto) !== null
    && p !== null && p <= 600
    && t !== null && t <= 20_000
    && /^\d{4}-\d{2}-\d{2}$/.test(String(vigenteHasta ?? '').trim())
}

export function etiquetaDisponibilidad(estado) {
  const mapa = {
    disponible: 'Disponible',
    disponible_sin_ventas: 'Disponible (0 ventas)',
    quiebre_stock: 'Quiebre de stock',
    no_disponible: 'No disponible',
  }
  return mapa[estado] || estado || '—'
}

export function periodoValido(texto) {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(String(texto ?? '').trim())
}

export function lineaGetnetValida({ fecha_liquidacion, referencia, monto_clp, comision_clp = '0' }) {
  return /^\d{4}-\d{2}-\d{2}$/.test(String(fecha_liquidacion ?? '').trim())
    && String(referencia ?? '').trim().length >= 1
    && enteroPositivo(monto_clp) !== null
    && enteroPositivo(comision_clp, true) !== null
}

export function abonoCreditoValido({ factura_id, monto_clp, referencia }) {
  return String(factura_id ?? '').trim().length >= 1
    && enteroPositivo(monto_clp) !== null
    && String(referencia ?? '').trim().length >= 3
}

export function fuenteMercadoValida({ competidor_id, url, metodo, responsable, licencia, vigencia_hasta }) {
  const u = String(url ?? '').trim()
  return String(competidor_id ?? '').trim().length >= 1
    && /^https:\/\/.+/.test(u)
    && ['api_oficial', 'manual'].includes(metodo)
    && String(responsable ?? '').trim().length >= 1
    && String(licencia ?? '').trim().length >= 1
    && /^\d{4}-\d{2}-\d{2}$/.test(String(vigencia_hasta ?? '').trim())
}

export function senalMercadoValida({ observacion_id, categoria, producto_nombre, precio_clp = '', confianza = '0.8' }) {
  if (!String(observacion_id ?? '').trim()) return false
  if (!String(categoria ?? '').trim() || !String(producto_nombre ?? '').trim()) return false
  if (String(precio_clp).trim() !== '' && enteroPositivo(precio_clp) === null) return false
  return decimalEnRango(confianza, 0, 1) !== null
}
