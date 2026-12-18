'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { pesos } from '../../lib/formato.js'
import { promocionValida, simulacionValida } from '../../lib/gestion.js'

const BASE_SIM = '/cafeteria/simulacion-precios'
const BASE_PROMO = '/cafeteria/promociones'

// RF-081 (Simulación de precios) y RF-082 (Promociones y merma): nada de aquí modifica la carta ni los precios.
export function ComercialCarta({ sucursal, productos, esGerencia, ejecutar }) {
  // --- Simulación de precios (RF-081)
  const [prodId, setProdId] = useState(productos[0]?.producto_id || '')
  const [sim, setSim] = useState({ precio1: '3000', unidades1: '100', precio2: '3300', unidades2: '90', costo: '', benchmark: '' })
  const [simulaciones, setSimulaciones] = useState([])
  const [motivoSim, setMotivoSim] = useState({})

  // --- Promociones y merma (RF-082)
  const [politica, setPolitica] = useState({ margen: '30', ventana: '3' })
  const [candidatos, setCandidatos] = useState([])
  const [promos, setPromos] = useState([])
  const [promoForm, setPromoForm] = useState({ producto_id: productos[0]?.producto_id || '', descuento: '20', demanda: '2', incremento: '50' })
  const [motivoPromo, setMotivoPromo] = useState({})
  const intentoSim = useRef(crypto.randomUUID())
  const intentoPromo = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const llamadas = [
      api(`${BASE_PROMO}/sucursales/${sucursal}`).catch(() => null),
      api(`${BASE_PROMO}/sucursales/${sucursal}/candidatos`).catch(() => null),
      ...(prodId ? [api(`${BASE_SIM}/${sucursal}/productos/${encodeURIComponent(prodId)}`).catch(() => null)] : []),
    ]
    const [rp, rc, rs] = await Promise.all(llamadas)
    if (rp && rp.estado === 200) setPromos(rp.datos.promociones || [])
    if (rc && rc.estado === 200) setCandidatos(rc.datos.candidatos || [])
    if (rs && rs.estado === 200) setSimulaciones(rs.datos.simulaciones || [])
  }, [sucursal, prodId])

  useEffect(() => { cargar() }, [cargar])

  async function crearSimulacion() {
    const escenarios = [
      { nombre: 'Base', precio_neto_clp: Number(sim.precio1), unidades: Number(sim.unidades1) },
      { nombre: 'Propuesto', precio_neto_clp: Number(sim.precio2), unidades: Number(sim.unidades2) },
    ]
    const cuerpo = {
      escenarios,
      ...(sim.costo.trim() ? { costo_variable_neto_clp: Number(sim.costo) } : {}),
      ...(sim.benchmark.trim() ? { benchmark_neto_clp: Number(sim.benchmark) } : {}),
    }
    const ok = await ejecutar(
      `sim:${sucursal}:${prodId}:${intentoSim.current}`,
      `${BASE_SIM}/${sucursal}/productos/${encodeURIComponent(prodId)}`,
      cuerpo,
      () => 'Simulación creada (no modifica la carta).',
    )
    if (ok) { intentoSim.current = crypto.randomUUID(); cargar() }
  }

  async function decidirSim(id, decision) {
    const ok = await ejecutar(
      `sim-dec:${id}:${decision}:${Date.now()}`,
      `${BASE_SIM}/${encodeURIComponent(id)}/decision`,
      { decision, motivo: (motivoSim[id] || '').trim() },
      () => `Simulación ${decision}.`,
    )
    if (ok) cargar()
  }

  async function fijarPolitica() {
    const ok = await ejecutar(
      `pol-promo:${Date.now()}`,
      `${BASE_PROMO}/politica`,
      { margen_minimo_pct: politica.margen, ventana_dias: Number(politica.ventana) },
      () => 'Política de margen mínimo aprobada.',
    )
    if (ok) cargar()
  }

  async function proponerPromo() {
    const ok = await ejecutar(
      `promo:${sucursal}:${intentoPromo.current}`,
      `${BASE_PROMO}/sucursales/${sucursal}/propuestas`,
      {
        items: [{ producto_id: promoForm.producto_id, cantidad: 1 }],
        descuento_pct: promoForm.descuento,
        demanda_base_diaria: promoForm.demanda,
        incremento_demanda_pct: promoForm.incremento,
      },
      (d) => (d.estado === 'bloqueada' ? `Propuesta bloqueada: ${d.motivo_bloqueo}` : `Propuesta creada (margen ${d.margen_pct}%).`),
    )
    if (ok) { intentoPromo.current = crypto.randomUUID(); cargar() }
  }

  async function decidirPromo(id, aprobar) {
    const ok = await ejecutar(
      `promo-dec:${id}:${aprobar}:${Date.now()}`,
      `${BASE_PROMO}/${encodeURIComponent(id)}/decision`,
      { aprobar, ...(motivoPromo[id]?.trim() ? { motivo: motivoPromo[id].trim() } : {}) },
      () => (aprobar ? 'Promoción aprobada (lista para activar sin tocar carta).' : 'Promoción rechazada.'),
    )
    if (ok) cargar()
  }

  async function activarPromo(id) {
    const ok = await ejecutar(`promo-act:${id}:${Date.now()}`, `${BASE_PROMO}/${encodeURIComponent(id)}/activacion`, {}, () => 'Promoción activada.')
    if (ok) cargar()
  }

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Simulación de precios (RF-081 · SDD-14)</h2>
        <p className="chico">Estima contribución por escenario sin modificar la carta ni igualar competidores automáticamente.</p>
        <div className="campos">
          <label>Producto
            <select value={prodId} onChange={(e) => setProdId(e.target.value)}>
              {productos.map((p) => <option key={p.producto_id} value={p.producto_id}>{p.nombre}</option>)}
            </select>
          </label>
          <label>Precio base CLP<input inputMode="numeric" value={sim.precio1} onChange={(e) => setSim((x) => ({ ...x, precio1: e.target.value }))} /></label>
          <label>Unidades base<input inputMode="numeric" value={sim.unidades1} onChange={(e) => setSim((x) => ({ ...x, unidades1: e.target.value }))} /></label>
          <label>Precio propuesto CLP<input inputMode="numeric" value={sim.precio2} onChange={(e) => setSim((x) => ({ ...x, precio2: e.target.value }))} /></label>
          <label>Unidades propuestas<input inputMode="numeric" value={sim.unidades2} onChange={(e) => setSim((x) => ({ ...x, unidades2: e.target.value }))} /></label>
          <label>Costo var. (vacío = histórico)<input inputMode="numeric" value={sim.costo} onChange={(e) => setSim((x) => ({ ...x, costo: e.target.value }))} /></label>
          <label>Benchmark contexto<input inputMode="numeric" value={sim.benchmark} onChange={(e) => setSim((x) => ({ ...x, benchmark: e.target.value }))} /></label>
        </div>
        <div>
          <button className="primario" disabled={!prodId || !simulacionValida(sim)} onClick={crearSimulacion}>Simular</button>
        </div>
        {simulaciones.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Versión / ID</th><th>Estado</th><th>Costo / origen</th><th>Decisión</th></tr></thead>
            <tbody>
              {simulaciones.map((s) => (
                <tr key={s.simulacion_id}>
                  <td className="chico">v{s.version} · {s.simulacion_id}</td>
                  <td>{s.estado}</td>
                  <td className="chico">{s.costo_variable_neto_clp ?? '—'} ({s.origen_costo})</td>
                  <td>
                    {s.estado === 'pendiente' ? (
                      <div className="fila">
                        <input placeholder="Motivo" value={motivoSim[s.simulacion_id] || ''}
                          onChange={(e) => setMotivoSim((x) => ({ ...x, [s.simulacion_id]: e.target.value }))} style={{ maxWidth: 150 }} />
                        <button className="primario" disabled={!(motivoSim[s.simulacion_id] || '').trim()}
                          onClick={() => decidirSim(s.simulacion_id, 'aprobada')}>Aprobar</button>
                        <button disabled={!(motivoSim[s.simulacion_id] || '').trim()}
                          onClick={() => decidirSim(s.simulacion_id, 'rechazada')}>Rechazar</button>
                      </div>
                    ) : <span className="chico">{s.motivo_decision || '—'}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel bloque">
        <h2>Promociones y reducción de merma (RF-082 · SDD-14)</h2>
        <p className="chico">Propone descuentos sobre lotes aptos próximos a vencer respetando el margen mínimo aprobado por Gerencia. No muta la carta.</p>
        {esGerencia && (
          <div className="campos">
            <label>Margen mínimo aprobado (%)<input value={politica.margen} onChange={(e) => setPolitica((x) => ({ ...x, margen: e.target.value }))} /></label>
            <label>Ventana vencimiento (días)<input inputMode="numeric" value={politica.ventana} onChange={(e) => setPolitica((x) => ({ ...x, ventana: e.target.value }))} /></label>
            <div><button onClick={fijarPolitica}>Fijar política</button></div>
          </div>
        )}
        {candidatos.length > 0 && (
          <p className="chico">Candidatos próximos a vencer aptos: {candidatos.map((c) => `${c.producto_id} (${c.dias_a_vencer}d)`).join(', ')}</p>
        )}
        <div className="campos">
          <label>Producto
            <select value={promoForm.producto_id} onChange={(e) => setPromoForm((x) => ({ ...x, producto_id: e.target.value }))}>
              {productos.map((p) => <option key={p.producto_id} value={p.producto_id}>{p.nombre}</option>)}
            </select>
          </label>
          <label>Descuento %<input value={promoForm.descuento} onChange={(e) => setPromoForm((x) => ({ ...x, descuento: e.target.value }))} /></label>
          <label>Demanda diaria base<input value={promoForm.demanda} onChange={(e) => setPromoForm((x) => ({ ...x, demanda: e.target.value }))} /></label>
          <label>Incremento demanda %<input value={promoForm.incremento} onChange={(e) => setPromoForm((x) => ({ ...x, incremento: e.target.value }))} /></label>
          <div><button className="primario" disabled={!promocionValida(promoForm)} onClick={proponerPromo}>Proponer promoción</button></div>
        </div>
        {promos.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Promoción</th><th>Precio / margen</th><th>Merma evitable</th><th>Estado</th><th>Acciones</th></tr></thead>
            <tbody>
              {promos.map((p) => (
                <tr key={p.promocion_id}>
                  <td className="chico">{p.tipo} · {p.promocion_id}</td>
                  <td>{pesos(p.precio_promo_clp)} ({p.margen_pct}%)</td>
                  <td className="chico">{p.merma_evitable_unidades} u · {pesos(p.merma_evitable_clp)}</td>
                  <td className={p.estado === 'bloqueada' ? 'alerta' : ''}>{p.estado}{p.motivo_bloqueo ? `: ${p.motivo_bloqueo}` : ''}</td>
                  <td>
                    {p.estado === 'propuesta' && (
                      <div className="fila">
                        <input placeholder="Motivo" value={motivoPromo[p.promocion_id] || ''}
                          onChange={(e) => setMotivoPromo((x) => ({ ...x, [p.promocion_id]: e.target.value }))} style={{ maxWidth: 130 }} />
                        <button className="primario" onClick={() => decidirPromo(p.promocion_id, true)}>Aprobar</button>
                        <button onClick={() => decidirPromo(p.promocion_id, false)}>Rechazar</button>
                      </div>
                    )}
                    {p.estado === 'aprobada' && <button className="primario" onClick={() => activarPromo(p.promocion_id)}>Activar</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}
