'use client'

import { useEffect, useState } from 'react'
import { useRouter } from 'next/navigation'
import { api, ApiCaida } from './api.js'
import { mensajeError } from './mensajes.js'
import { pantallasPara } from './roles.js'
import { Avisos } from './avisos.js'

/** Usuario, roles y sucursales que puede operar. Sin sesión, vuelve al ingreso. */
export function useAmbito() {
  const router = useRouter()
  const [ambito, setAmbito] = useState(null)
  const [sucursal, setSucursal] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    api('/cafeteria/yo')
      .then((r) => {
        if (r.estado === 401) return router.replace('/')
        if (r.estado !== 200) return setError(mensajeError(r.estado, r.datos))
        setAmbito(r.datos)
        if (r.datos.sucursales.length) setSucursal(r.datos.sucursales[0].sucursal_id)
      })
      .catch((e) => setError(e instanceof ApiCaida ? 'No hay conexión con el sistema.' : 'Error inesperado.'))
  }, [router])

  async function salir() {
    await api('/sesion', { metodo: 'DELETE' }).catch(() => {})
    router.replace('/')
  }

  return { ambito, sucursal, setSucursal, error, salir }
}

export function Barra({ titulo, ambito, sucursal, setSucursal, salir, children }) {
  return (
    <header className="barra">
      <span className="marca">Fadwa</span>
      <strong>{titulo}</strong>
      {ambito && pantallasPara(ambito.roles).length > 1 && (
        <nav className="fila" aria-label="Pantallas">
          {pantallasPara(ambito.roles).map((p) => (
            <a key={p.ruta} href={p.ruta} className="enlace">{p.nombre}</a>
          ))}
        </nav>
      )}
      {ambito && ambito.sucursales.length > 1 && (
        <select value={sucursal} onChange={(e) => setSucursal(e.target.value)} style={{ width: 'auto' }} aria-label="Sucursal">
          {ambito.sucursales.map((s) => <option key={s.sucursal_id} value={s.sucursal_id}>{s.nombre}</option>)}
        </select>
      )}
      {children}
      <span className="esp" />
      {ambito && <Avisos />}
      {ambito && <span className="chico">{ambito.usuario}</span>}
      <button onClick={salir}>Salir</button>
    </header>
  )
}
