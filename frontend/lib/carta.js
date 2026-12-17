// Reglas de la pantalla de carta y QR de mesa (RF-010, RF-050). Sin navegador, para probarlas con node --test.
// El servicio decide permisos y valida igual; esto solo evita enviar lo evidentemente mal escrito.

/** «2.500», «$ 2500» o «2500» → 2500 (entero en pesos). Devuelve null si no es un precio válido. */
export function precioDeTexto(texto) {
  const limpio = String(texto ?? '').replace(/[\s$]/g, '').replace(/\./g, '')
  if (!/^\d{1,9}$/.test(limpio)) return null
  const n = Number(limpio)
  return n > 0 ? n : null
}

/** Frase de por qué un precio escrito no sirve; '' si sirve o está vacío (nada que corregir todavía). */
export function problemaPrecio(texto) {
  if (String(texto ?? '').trim() === '') return ''
  return precioDeTexto(texto) === null ? 'Escribe el precio en pesos, sin decimales y mayor que cero.' : ''
}

/** Qué se publicaría: «2 productos con cambios» / «La carta pública está al día». */
export function resumenPendiente(estado) {
  if (!estado || !estado.revision) return 'Todavía no hay una carta pública publicada.'
  if (!estado.pendientes) return 'La carta pública está al día con la de caja.'
  const n = estado.pendientes
  return `${n} ${n === 1 ? 'producto con cambios' : 'productos con cambios'} sin publicar.`
}

/** Estado legible del canal QR de una mesa. */
export function textoCanalQr(mesa) {
  if (!mesa.emitido) return 'Sin QR emitido'
  if (mesa.bloqueada) return 'Bloqueada por PIN incorrecto'
  return mesa.canal === 'cerrado' ? 'Cerrado' : 'Abierto'
}
