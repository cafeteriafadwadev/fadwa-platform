// Traduce las respuestas del servicio a frases para el equipo.

const CODIGOS = {
  conflicto_version: 'Otra persona cambió esta cuenta. Se recargó; revisa y vuelve a intentar.',
  clave_reutilizada: 'Esta acción ya se registró con otros datos. Recarga la pantalla.',
  transicion_invalida: 'Esa acción no corresponde al estado actual.',
  segundo_factor_requerido: 'Tu rol exige verificación en dos pasos. Actívala antes de operar.',
  codigo_totp_requerido: 'Ingresa el código de tu aplicación de verificación.',
  no_encontrado: 'No existe o no tienes acceso.',
}

export function mensajeError(estado, datos) {
  const detalle = datos && datos.detail
  const codigo = typeof detalle === 'string' ? detalle : detalle && detalle.codigo
  if (codigo && CODIGOS[codigo]) {
    const extra = typeof detalle === 'object' && detalle.detalle ? ` (${detalle.detalle})` : ''
    return CODIGOS[codigo] + (codigo === 'transicion_invalida' ? extra : '')
  }
  if (estado === 401) return 'Tu sesión terminó. Vuelve a ingresar.'
  if (estado === 403) return 'Tu rol no permite esta acción.'
  if (estado === 404) return CODIGOS.no_encontrado
  if (estado === 429) return 'Demasiados intentos. Espera unos minutos.'
  if (estado >= 500) return 'El sistema tuvo un problema. Intenta de nuevo; no se duplicará.'
  return typeof detalle === 'string' ? detalle : 'No se pudo completar la acción.'
}
