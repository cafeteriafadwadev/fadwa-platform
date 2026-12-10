// Service worker de Fadwa: solo muestra los avisos que llegan al teléfono y abre su pantalla al tocarlos.
// No guarda páginas ni datos (sin modo sin conexión): la información siempre viene del sistema.
self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()))

function enlaceInterno(enlace) {
  return typeof enlace === 'string' && /^\/[a-z0-9/_-]*$/i.test(enlace) ? enlace : '/'
}

self.addEventListener('push', (evento) => {
  let datos = {}
  try { datos = evento.data ? evento.data.json() : {} } catch { datos = {} }
  evento.waitUntil(self.registration.showNotification(datos.titulo || 'Fadwa', {
    body: datos.texto || 'Tienes un aviso nuevo.',
    icon: '/icono-192.png',
    badge: '/insignia-96.png',
    tag: datos.id || undefined,
    data: { enlace: enlaceInterno(datos.enlace) },
  }))
})

self.addEventListener('notificationclick', (evento) => {
  evento.notification.close()
  const destino = new URL(enlaceInterno(evento.notification.data && evento.notification.data.enlace), self.location.origin).href
  evento.waitUntil((async () => {
    const ventanas = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
    for (const v of ventanas) {
      if (new URL(v.url).origin === self.location.origin && 'navigate' in v) { await v.focus(); return v.navigate(destino) }
    }
    return self.clients.openWindow(destino)
  })())
})
