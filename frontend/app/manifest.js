// La aplicación se puede instalar en el teléfono (ícono en la pantalla de inicio) y recibir avisos (ADR-0011).
export default function manifest() {
  return {
    name: 'Fadwa · Operación',
    short_name: 'Fadwa',
    description: 'Caja, cocina, bodega y efectivo de Cafetería Fadwa',
    start_url: '/',
    scope: '/',
    display: 'standalone',
    background_color: '#f8f4eb',
    theme_color: '#307f80',
    lang: 'es-CL',
    icons: [
      { src: '/icono-192.png', sizes: '192x192', type: 'image/png' },
      { src: '/icono-512.png', sizes: '512x512', type: 'image/png' },
    ],
  }
}
