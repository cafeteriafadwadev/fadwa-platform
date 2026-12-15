// Service worker de Fadwa: muestra los avisos que llegan al teléfono y abre su pantalla al tocarlos, y guarda la
// «cáscara» de las pantallas (código y estilos, nunca datos) para que la caja abra aunque no haya internet (RF-062, ADR-0018).
// Lo que viene del sistema (/api) nunca se guarda aquí: los datos sin conexión los maneja la pantalla, en el equipo.
const CASCARA = 'fadwa-cascara-v1'

self.addEventListener('install', () => self.skipWaiting())
self.addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const nombre of await caches.keys()) if (nombre.startsWith('fadwa-cascara-') && nombre !== CASCARA) await caches.delete(nombre)
  await self.clients.claim()
})()))

self.addEventListener('fetch', (evento) => {
  const pedido = evento.request
  if (pedido.method !== 'GET') return
  const url = new URL(pedido.url)
  if (url.origin !== self.location.origin || url.pathname.startsWith('/api/') || url.pathname === '/sw.js') return
  if (url.pathname.startsWith('/_next/static/')) {
    // Archivos con nombre único por versión: si ya está guardado, sirve; si no, se pide y se guarda.
    evento.respondWith(caches.open(CASCARA).then(async (c) => (await c.match(pedido)) || guardar(c, pedido, await fetch(pedido))))
  } else if (pedido.mode === 'navigate') {
    // Pantallas: siempre del sistema si hay red; sin red, la última copia guardada de esa pantalla.
    evento.respondWith(caches.open(CASCARA).then(async (c) => {
      try {
        return guardar(c, url.pathname, await fetch(pedido))
      } catch (e) {
        const copia = await c.match(url.pathname)
        if (copia) return copia
        throw e
      }
    }))
  }
})

function guardar(cache, clave, respuesta) {
  if (respuesta.ok && respuesta.type === 'basic' && !respuesta.redirected) cache.put(clave, respuesta.clone())
  return respuesta
}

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
