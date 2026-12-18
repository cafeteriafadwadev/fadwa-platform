'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { enteroPositivo } from '../../lib/gestion.js'

const BASE = '/cafeteria/fidelizacion'

// RF-051 / SDD-13 (CA-13.01): socios, acumulación/reversa idempotente, canjes seguros y opt-out de campañas.
export function PanelFidelizacion({ puedeOperar, ejecutar }) {
  const [socios, setSocios] = useState([])
  const [elegibles, setElegibles] = useState([])
  const [nuevo, setNuevo] = useState({ identificador: '', nombre: '', nivel: 'bronce', opt_out_campanas: false })
  const [mov, setMov] = useState({ socio_id: '', puntos: '50', referencia: '', recompensa: 'te-sobre', motivo: '' })
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    const [r1, r2] = await Promise.all([
      api(`${BASE}/socios`).catch(() => null),
      api(`${BASE}/campanas/elegibles`).catch(() => null),
    ])
    if (r1 && r1.estado === 200) {
      setSocios(r1.datos.socios || [])
      if (!mov.socio_id && r1.datos.socios?.[0]) setMov((m) => ({ ...m, socio_id: r1.datos.socios[0].socio_id }))
    }
    if (r2 && r2.estado === 200) setElegibles(r2.datos.elegibles || [])
  }, [mov.socio_id])

  useEffect(() => { cargar() }, [cargar])

  async function crearSocio() {
    const ok = await ejecutar(
      `fid-socio:${intento.current}`,
      `${BASE}/socios`,
      { ...nuevo, identificador: nuevo.identificador.trim(), nombre: nuevo.nombre.trim() },
      () => 'Socio registrado en el programa de fidelización.',
    )
    if (ok) { setNuevo({ identificador: '', nombre: '', nivel: 'bronce', opt_out_campanas: false }); intento.current = crypto.randomUUID(); cargar() }
  }

  async function toggleOptOut(s) {
    const ok = await ejecutar(
      `fid-opt:${s.socio_id}:${Date.now()}`,
      `${BASE}/socios/${encodeURIComponent(s.socio_id)}/opt-out`,
      { opt_out_campanas: !s.opt_out_campanas },
      () => (!s.opt_out_campanas ? `${s.nombre} excluido de campañas (opt-out).` : `${s.nombre} incluido nuevamente en campañas.`),
    )
    if (ok) cargar()
  }

  async function acumular() {
    const pts = enteroPositivo(mov.puntos)
    const ok = await ejecutar(
      `fid-acum:${mov.socio_id}:${mov.referencia}:${Date.now()}`,
      `${BASE}/socios/${encodeURIComponent(mov.socio_id)}/acumulaciones`,
      { puntos: pts, referencia_venta: mov.referencia.trim() },
      (d) => (d.repetido ? 'Esa referencia de venta ya había acumulado puntos (sin duplicar).' : `Puntos acumulados. Saldo: ${d.saldo_puntos}.`),
    )
    if (ok) cargar()
  }

  async function canjear() {
    const pts = enteroPositivo(mov.puntos)
    const ok = await ejecutar(
      `fid-canje:${mov.socio_id}:${Date.now()}`,
      `${BASE}/socios/${encodeURIComponent(mov.socio_id)}/canjes`,
      { puntos: pts, recompensa: mov.recompensa.trim() },
      (d) => `Canje registrado. Saldo restante: ${d.saldo_puntos}.`,
    )
    if (ok) cargar()
  }

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Fidelización, puntos y campañas (RF-051 · SDD-13)</h2>
        <p className="chico">
          Elegibles activos para campañas: <strong>{elegibles.length}</strong> (los socios con opt-out se excluyen automáticamente).
          Acumulación y reversa son idempotentes por referencia de venta; el canje bloquea sobregiros.
        </p>
        {puedeOperar && (
          <div className="campos">
            <label>Identificador (correo/RUT/tel)<input value={nuevo.identificador} onChange={(e) => setNuevo((x) => ({ ...x, identificador: e.target.value }))} /></label>
            <label>Nombre<input value={nuevo.nombre} onChange={(e) => setNuevo((x) => ({ ...x, nombre: e.target.value }))} /></label>
            <label>Nivel
              <select value={nuevo.nivel} onChange={(e) => setNuevo((x) => ({ ...x, nivel: e.target.value }))}>
                <option value="bronce">Bronce</option>
                <option value="plata">Plata</option>
                <option value="oro">Oro</option>
              </select>
            </label>
            <div><button className="primario" disabled={nuevo.identificador.trim().length < 2 || !nuevo.nombre.trim()} onClick={crearSocio}>Registrar socio</button></div>
          </div>
        )}
        {puedeOperar && socios.length > 0 && (
          <div className="campos" style={{ marginTop: '.6rem' }}>
            <label>Socio
              <select value={mov.socio_id} onChange={(e) => setMov((x) => ({ ...x, socio_id: e.target.value }))}>
                {socios.map((s) => <option key={s.socio_id} value={s.socio_id}>{s.nombre} ({s.saldo_puntos} pts)</option>)}
              </select>
            </label>
            <label>Puntos<input inputMode="numeric" value={mov.puntos} onChange={(e) => setMov((x) => ({ ...x, puntos: e.target.value }))} style={{ maxWidth: 90 }} /></label>
            <label>Referencia venta<input value={mov.referencia} placeholder="CTA-..." onChange={(e) => setMov((x) => ({ ...x, referencia: e.target.value }))} /></label>
            <label>Recompensa<input value={mov.recompensa} onChange={(e) => setMov((x) => ({ ...x, recompensa: e.target.value }))} /></label>
            <div className="fila">
              <button disabled={!mov.socio_id || enteroPositivo(mov.puntos) === null || !mov.referencia.trim()} onClick={acumular}>Acumular</button>
              <button disabled={!mov.socio_id || enteroPositivo(mov.puntos) === null || !mov.recompensa.trim()} onClick={canjear}>Canjear</button>
            </div>
          </div>
        )}
      </section>

      <section className="panel">
        <h3>Socios registrados ({socios.length})</h3>
        {socios.length === 0 ? <p className="chico">No hay socios registrados aún.</p> : (
          <table className="tabla">
            <thead><tr><th>Socio</th><th>Nivel</th><th>Saldo puntos</th><th>Campañas</th><th /></tr></thead>
            <tbody>
              {socios.map((s) => (
                <tr key={s.socio_id}>
                  <td><strong>{s.nombre}</strong><div className="chico">{s.identificador}</div></td>
                  <td>{s.nivel}</td>
                  <td><strong>{s.saldo_puntos}</strong></td>
                  <td>{s.opt_out_campanas ? <span className="alerta">Excluido (opt-out)</span> : 'Elegible'}</td>
                  <td>{puedeOperar && <button onClick={() => toggleOptOut(s)}>{s.opt_out_campanas ? 'Reactivar campañas' : 'Marcar opt-out'}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}
