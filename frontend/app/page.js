'use client'

import { useState } from 'react'
import { useRouter } from 'next/navigation'
import { api, ApiCaida } from '../lib/api.js'
import { mensajeError } from '../lib/mensajes.js'
import { pantallaInicial } from '../lib/roles.js'

export default function Ingreso() {
  const router = useRouter()
  const [usuario, setUsuario] = useState('')
  const [clave, setClave] = useState('')
  const [totp, setTotp] = useState('')
  const [pideCodigo, setPideCodigo] = useState(false)
  const [error, setError] = useState('')
  const [ocupado, setOcupado] = useState(false)

  async function entrar(e) {
    e.preventDefault()
    setOcupado(true)
    setError('')
    try {
      const cuerpo = { usuario, clave }
      if (pideCodigo) cuerpo.totp = totp
      const r = await api('/sesion', { metodo: 'POST', cuerpo })
      if (r.estado === 200) {
        const yo = await api('/cafeteria/yo')
        router.push(pantallaInicial(yo.estado === 200 ? yo.datos.roles : []))
        return
      }
      if (r.estado === 401 && r.datos.detail === 'codigo_totp_requerido') {
        setPideCodigo(true)
        setError('')
        return
      }
      setError(mensajeError(r.estado, r.datos))
    } catch (err) {
      setError(err instanceof ApiCaida ? 'No hay conexión con el sistema.' : 'Error inesperado.')
    } finally {
      setOcupado(false)
    }
  }

  return (
    <main className="ingreso panel">
      <h1>Fadwa</h1>
      <p className="chico">Caja y cocina</p>
      {error && <div className="aviso error" role="alert">{error}</div>}
      <form onSubmit={entrar} style={{ display: 'grid', gap: '.8rem' }}>
        <label>Usuario<input value={usuario} onChange={(e) => setUsuario(e.target.value)} autoComplete="username" required /></label>
        <label>Clave<input type="password" value={clave} onChange={(e) => setClave(e.target.value)} autoComplete="current-password" required /></label>
        {pideCodigo && (
          <label>Código de verificación (6 dígitos)
            <input value={totp} onChange={(e) => setTotp(e.target.value)} inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" required autoFocus />
          </label>
        )}
        <button className="primario" disabled={ocupado}>{ocupado ? 'Ingresando…' : 'Ingresar'}</button>
      </form>
    </main>
  )
}
