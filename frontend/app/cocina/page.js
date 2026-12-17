'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, accion, ApiCaida } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { minutosDesde, nombreEstacion, nombreEstado } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'
import { ESTACIONES, leerParametros } from '../../lib/cocina.js'

const CADA_MS = 5000
const DEMORA_MIN = 15

// Pantalla de cocina/barra (KDS): muestra lo enviado y permite marcarlo listo.
export default function Cocina() {
  const { ambito, sucursal, setSucursal, error: errorAmbito, salir } = useAmbito()
  const [estacion, setEstacion] = useState('cocina')
  const [comandas, setComandas] = useState([])
  const [error, setError] = useState('')
  const [sinRed, setSinRed] = useState(false)
  const [ahora, setAhora] = useState(Date.now())
  const [cargado, setCargado] = useState(false)
  const [pantalla, setPantalla] = useState(false) // monitor fijo: letra grande, sin menú (/cocina?estacion=barra&pantalla=1)

  useEffect(() => {
    const p = leerParametros(window.location.search)
    if (p.estacion) setEstacion(p.estacion)
    setPantalla(p.pantalla)
  }, [])
  // Un monitor fijo no debe apagarse solo mientras hay pedidos por salir.
  useEffect(() => {
    if (!pantalla || !('wakeLock' in navigator)) return undefined
    let cerrojo = null
    const pedir = () => navigator.wakeLock.request('screen').then((w) => { cerrojo = w }).catch(() => {})
    pedir()
    const volver = () => { if (document.visibilityState === 'visible') pedir() }
    document.addEventListener('visibilitychange', volver)
    return () => { document.removeEventListener('visibilitychange', volver); if (cerrojo) cerrojo.release().catch(() => {}) }
  }, [pantalla])

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const r = await api(`/cafeteria/sucursales/${sucursal}/estaciones/${estacion}/pendientes`)
      setSinRed(false)
      if (r.estado === 200) {
        setComandas(r.datos)
        setCargado(true)
        setError('')
      } else setError(mensajeError(r.estado, r.datos))
    } catch (e) {
      if (e instanceof ApiCaida) setSinRed(true)
    }
    setAhora(Date.now())
  }, [sucursal, estacion])

  useEffect(() => {
    cargar()
    const t = setInterval(cargar, CADA_MS)
    return () => clearInterval(t)
  }, [cargar])

  async function lista(unidadId) {
    let fallo = ''
    try {
      const r = await accion(`preparada:${unidadId}`, `/cafeteria/unidades/${unidadId}/preparada`)
      if (r.estado !== 200) fallo = mensajeError(r.estado, r.datos)
    } catch {
      setSinRed(true)
    }
    await cargar()
    if (fallo) setError(fallo) // después de recargar, para que no se borre el aviso
  }

  async function entregada(unidadId) {
    let fallo = ''
    try {
      const r = await accion(`entrega:${unidadId}`, `/cafeteria/unidades/${unidadId}/entrega`)
      if (r.estado !== 200) fallo = mensajeError(r.estado, r.datos)
    } catch {
      setSinRed(true)
    }
    await cargar()
    if (fallo) setError(fallo)
  }

  return (
    <>
      {pantalla ? (
        <header className="barra kds-cabecera">
          <strong>{nombreEstacion(estacion)}</strong>
          <span className="chico">{comandas.length} {comandas.length === 1 ? 'pedido' : 'pedidos'}</span>
          <span className="esp" />
          {sinRed && <span className="alerta">Sin conexión</span>}
          <span className="chico">{new Date(ahora).toLocaleTimeString('es-CL', { timeZone: 'America/Santiago', hour: '2-digit', minute: '2-digit' })}</span>
        </header>
      ) : (
        <Barra titulo="Cocina y barra" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir}>
          <div className="fila">
            {ESTACIONES.map((e) => (
              <button key={e} className={e === estacion ? 'primario' : ''} onClick={() => { setEstacion(e); setCargado(false) }}>{nombreEstacion(e)}</button>
            ))}
          </div>
        </Barra>
      )}
      <main className={`pagina ${pantalla ? 'kds-grande' : ''}`}>
        {(errorAmbito || error) && <div className="aviso error" role="alert">{errorAmbito || error}</div>}
        {sinRed && !pantalla && <div className="aviso error" role="status">Sin conexión. Lo que ves puede estar desactualizado; se reintenta solo.</div>}
        {cargado && comandas.length === 0 && <p className="chico">No hay pedidos pendientes en {nombreEstacion(estacion).toLowerCase()}.</p>}
        <section className="kds">
          {comandas.map((c) => {
            const min = minutosDesde(c.enviada_en, ahora)
            return (
              <article key={c.comanda_id} className={`ticket ${min !== null && min >= DEMORA_MIN ? 'demorado' : ''}`}>
                <div className="fila" style={{ justifyContent: 'space-between' }}>
                  <h3>{c.mesa_id ? (c.mesa || `Mesa ${c.mesa_id}`) : c.responsable || 'Para llevar'}</h3>
                  <span className="chico">{min === null ? '' : `${min} min`}{c.revision > 1 ? ` · cambio ${c.revision}` : ''}</span>
                </div>
                <ul className="lista">
                  {c.unidades.map((u) => (
                    <li key={u.unidad_id}>
                      <span className={`estado-${u.estado}`}>
                        {u.producto}
                        {u.observacion && <span className="chico"> · {u.observacion}</span>}
                        {u.estado !== 'enviada' && <span className="chico"> ({nombreEstado(u.estado)})</span>}
                      </span>
                      {u.estado === 'enviada' && <button className="primario" onClick={() => lista(u.unidad_id)}>Listo</button>}
                      {u.estado === 'preparada' && <button onClick={() => entregada(u.unidad_id)}>Entregado</button>}
                    </li>
                  ))}
                </ul>
              </article>
            )
          })}
        </section>
      </main>
    </>
  )
}
