// Reglas de presentación de los avisos (sin React, para probarlas con node --test).

/** Texto del botón de avisos: «Avisos» o «Avisos (3)». */
export function etiquetaAvisos(sinLeer) {
  return sinLeer > 0 ? `Avisos (${sinLeer > 99 ? '99+' : sinLeer})` : 'Avisos'
}

/** Solo rutas internas de la aplicación: un enlace de aviso nunca saca al usuario a otro sitio. */
export function enlaceSeguro(enlace) {
  return typeof enlace === 'string' && /^\/[a-z0-9/_-]*$/i.test(enlace) ? enlace : '/'
}

/** Clave VAPID (base64url) a bytes, como la pide pushManager.subscribe. */
export function claveABytes(base64url) {
  const relleno = '='.repeat((4 - (base64url.length % 4)) % 4)
  const binario = atob((base64url + relleno).replace(/-/g, '+').replace(/_/g, '/'))
  return Uint8Array.from(binario, (c) => c.charCodeAt(0))
}

/**
 * Qué puede hacer este teléfono o navegador con las notificaciones.
 * 'no_soportado' | 'instalar_iphone' (iPhone: primero agregar a la pantalla de inicio) | 'bloqueado' | 'disponible'
 */
export function estadoNotificaciones({ tieneSW, tienePush, permiso, esIphone, instalada }) {
  if (esIphone && !instalada) return 'instalar_iphone'
  if (!tieneSW || !tienePush) return 'no_soportado'
  if (permiso === 'denied') return 'bloqueado'
  return 'disponible'
}
