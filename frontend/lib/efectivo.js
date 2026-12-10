// Validaciones de la pantalla de efectivo (custodia y depósitos). El servicio vuelve a validar todo.

/** Entero en pesos, sin puntos ni decimales. `cero` permite $0 (recepción vacía). null si no es válido. */
export function montoEnteroPositivo(texto, cero = false) {
  const limpio = String(texto ?? '').trim().replace(/\./g, '')
  if (!/^\d+$/.test(limpio)) return null
  const n = Number(limpio)
  if (!Number.isSafeInteger(n) || n > 1_000_000_000 || (!cero && n === 0)) return null
  return n
}

/** Al menos una aplicación, cada una con monto válido y sin pasar lo que está en custodia. */
export function aplicacionesValidas(aplicaciones) {
  return aplicaciones.length > 0 && aplicaciones.every((a) => a.monto_clp !== null && a.monto_clp > 0 && a.monto_clp <= a.maximo)
}
