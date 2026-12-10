'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'
import { fechaChile } from './formato.js'
import { enlaceSeguro, etiquetaAvisos } from './avisos_texto.js'

const CADA_MS = 60_000

// Avisos dentro de la aplicación (D-12): campana en la barra con los avisos del rol del usuario.
// Se actualiza sola cada minuto; al abrir un aviso queda leído y lleva a su pantalla.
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
        </div>
      )}
    </div>
  )
}
