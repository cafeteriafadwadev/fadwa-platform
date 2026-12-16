/** El front no calcula negocio: solo habla con el servicio por /api.
 *  BACKEND_URL (origen del servicio en Railway) se fija en Vercel; sin ella
 *  el rewrite no existe y /api responde 404, nunca a un destino por defecto. */
const backend = (process.env.BACKEND_URL || '').replace(/\/$/, '')
const esProduccion = process.env.NODE_ENV === 'production'

const seguridad = [
  { key: 'X-Robots-Tag', value: 'noindex, nofollow' },
  { key: 'X-Frame-Options', value: 'DENY' },
  { key: 'X-Content-Type-Options', value: 'nosniff' },
  { key: 'Referrer-Policy', value: 'no-referrer' },
  { key: 'Permissions-Policy', value: 'camera=(), microphone=(), geolocation=()' },
]

// CSP solo en producción. En `next dev` React/Turbopack usan eval para el
// overlay de errores; con CSP el consola muestra el fallo aunque el login funcione.
if (esProduccion) {
  seguridad.push({
    key: 'Content-Security-Policy',
    value: "default-src 'self'; base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; img-src 'self' data:; font-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; connect-src 'self'",
  })
}

export default {
  // Solo desarrollo: Next 16 bloquea los recursos de `next dev` pedidos desde 127.0.0.1 y el front no hidrata
  // (el login se enviaba como GET). En producción esta clave no tiene efecto.
  allowedDevOrigins: ['127.0.0.1', 'localhost'],
  env: { API_BASE_URL: process.env.API_BASE_URL || '/api' },
  async rewrites() {
    return backend ? [{ source: '/api/:path*', destination: `${backend}/:path*` }] : []
  },
  async headers() {
    return [
      { source: '/(.*)', headers: seguridad },
      // El service worker se revisa en cada visita para que un cambio llegue de inmediato.
      { source: '/sw.js', headers: [{ key: 'Cache-Control', value: 'no-cache, no-store, must-revalidate' },
        { key: 'Content-Type', value: 'application/javascript; charset=utf-8' }] },
    ]
  },
}
