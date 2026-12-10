'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import { fechaChile } from './formato.js'
import { claveABytes, enlaceSeguro, estadoNotificaciones, etiquetaAvisos } from './avisos_texto.js'

const CADA_MS = 60_000

function ambiente() {
  const nav = typeof navigator !== 'undefined' ? navigator : {}
  const ua = nav.userAgent || ''
  return {
    tieneSW: 'serviceWorker' in nav,
    tienePush: typeof window !== 'undefined' && 'PushManager' in window,
    permiso: typeof Notification !== 'undefined' ? Notification.permission : 'default',
    esIphone: /iPhone|iPad|iPod/.test(ua),
    instalada: typeof window !== 'undefined' && (window.matchMedia?.('(display-mode: standalone)').matches || nav.standalone === true),
  }
}

// Notificaciones en el teléfono (Web Push): avisan aunque la aplicación esté cerrada.
function NotificacionesTelefono() {
  const [estado, setEstado] = useState('cargando') // cargando | apagado | instalar_iphone | no_soportado | bloqueado | disponible | activo
  const [mensaje, setMensaje] = useState('')

  useEffect(() => {
    (async () => {
      const e = estadoNotificaciones(ambiente())
      if (e !== 'disponible') return setEstado(e)
      try {
        const r = await api('/cafeteria/avisos/push/clave')
        if (r.estado !== 200) return setEstado('apagado')
        const registro = await navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' })
        setEstado((await registro.pushManager.getSubscription()) ? 'activo' : 'disponible')
      } catch { setEstado('no_soportado') }
    })()
  }, [])

  async function activar() {
    setMensaje('')
    try {
      const permiso = await Notification.requestPermission()
      if (permiso !== 'granted') { setEstado(permiso === 'denied' ? 'bloqueado' : 'disponible'); return }
      const r = await api('/cafeteria/avisos/push/clave')
      if (r.estado !== 200) { setEstado('apagado'); return }
      const registro = await navigator.serviceWorker.ready
      const sus = await registro.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: claveABytes(r.datos.clave_publica) })
      const g = await api('/cafeteria/avisos/push/suscripcion', { metodo: 'POST', cuerpo: sus.toJSON() })
      if (g.estado === 200) { setEstado('activo'); setMensaje('Listo: los avisos también llegarán a este teléfono.') }
      else { await sus.unsubscribe(); setMensaje('No se pudo activar. Intenta de nuevo.') }
    } catch { setMensaje('No se pudo activar en este teléfono.') }
  }

  async function desactivar() {
    try {
      const registro = await navigator.serviceWorker.ready
      const sus = await registro.pushManager.getSubscription()
      if (sus) {
        await api('/cafeteria/avisos/push/baja', { metodo: 'POST', cuerpo: { endpoint: sus.endpoint } })
        await sus.unsubscribe()
      }
      setEstado('disponible'); setMensaje('Este teléfono ya no recibirá avisos.')
    } catch { setMensaje('No se pudo desactivar.') }
  }

  const textos = {
    apagado: 'Las notificaciones al teléfono aún no están activadas en el sistema.',
    instalar_iphone: 'En iPhone: abre esta página en Safari, toca Compartir y luego «Agregar a pantalla de inicio». Entra desde ese ícono y vuelve aquí para activar los avisos.',
    no_soportado: 'Este navegador no permite notificaciones. En Android usa Chrome.',
    bloqueado: 'Las notificaciones están bloqueadas para esta página. Actívalas en los ajustes del navegador o del teléfono.',
  }
  if (estado === 'cargando') return null
  return (
    <div className="aviso-telefono">
      <strong>Avisos en este teléfono</strong>
      {textos[estado] && <span className="chico">{textos[estado]}</span>}
      {estado === 'disponible' && <button className="primario" onClick={activar}>Activar avisos en este teléfono</button>}
      {estado === 'activo' && <><span className="chico">Activados: te avisaremos aunque la aplicación esté cerrada.</span>
        <button onClick={desactivar}>Desactivar en este teléfono</button></>}
      {mensaje && <span className="chico">{mensaje}</span>}
    </div>
  )
}

// Avisos dentro de la aplicación (D-12): botón en la barra con los avisos del rol del usuario.
// Se actualiza solo cada minuto; al abrir un aviso queda leído y lleva a su pantalla.
export function Avisos() {
  const [datos, setDatos] = useState({ sin_leer: 0, avisos: [] })
  const [abierto, setAbierto] = useState(false)

  const cargar = useCallback(async () => {
    try {
      const r = await api('/cafeteria/avisos')
      if (r.estado === 200) setDatos(r.datos)
    } catch { /* sin red: se reintenta en el próximo ciclo */ }
  }, [])

  useEffect(() => {
    cargar()
    const t = setInterval(cargar, CADA_MS)
    return () => clearInterval(t)
  }, [cargar])

  async function abrir(a) {
    if (!a.leido) await api(`/cafeteria/avisos/${encodeURIComponent(a.aviso_id)}/leido`, { metodo: 'POST' }).catch(() => {})
    window.location.href = enlaceSeguro(a.enlace)
  }

  return (
    <div className="avisos">
      <button onClick={() => setAbierto((x) => !x)} aria-expanded={abierto}
        className={datos.sin_leer > 0 ? 'primario' : ''}>{etiquetaAvisos(datos.sin_leer)}</button>
      {abierto && (
        <div className="avisos-lista panel" role="dialog" aria-label="Avisos">
          {datos.avisos.length === 0 && <p className="chico">No tienes avisos.</p>}
          {datos.avisos.map((a) => (
            <button key={a.aviso_id} className={`aviso-item ${a.leido ? 'leido' : ''}`} onClick={() => abrir(a)}>
              <strong>{a.titulo}</strong>
              <span>{a.texto}</span>
              <span className="chico">{fechaChile(a.creado_en)}{a.leido ? ' · leído' : ''}</span>
            </button>
          ))}
          <NotificacionesTelefono />
        </div>
      )}
    </div>
  )
}
