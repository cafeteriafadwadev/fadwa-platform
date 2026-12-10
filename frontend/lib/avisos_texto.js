// Reglas de presentación de los avisos (sin React, para probarlas con node --test).

/** Texto del botón de avisos: «Avisos» o «Avisos (3)». */
export function etiquetaAvisos(sinLeer) {
  return sinLeer > 0 ? `Avisos (${sinLeer > 99 ? '99+' : sinLeer})` : 'Avisos'
}

/** Solo rutas internas de la aplicación: un enlace de aviso nunca saca al usuario a otro sitio. */
export function enlaceSeguro(enlace) {
  return typeof enlace === 'string' && /^\/[a-z0-9/_-]*$/i.test(enlace) ? enlace : '/'
}
