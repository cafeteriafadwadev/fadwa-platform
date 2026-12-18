'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { pesos } from '../../lib/formato.js'
import { enteroPositivo, necesidadFinanciamientoValida, ofertaFinanciamientoValida } from '../../lib/gestion.js'

const BASE = '/cafeteria/financiamiento'

// RF-005 / SDD-18 (CA-18.01): necesidades, comparación de ofertas y decisión humana (simulación interna).
export function PanelFinanciamiento({ puedeGestionar, esGerencia, ejecutar }) {
  const [lista, setLista] = useState([])
  const [selId, setSelId] = useState('')
  const [comp, setComp] = useState(null)
  const [nec, setNec] = useState({ titulo: '', monto: '', motivo: '' })
  const [ofe, setOfe] = useState({ entidad: '', monto: '', plazo: '24', tasaBps: '1200', vigenteHasta: '' })
  const [dec, setDec] = useState({ decision: 'aceptar', oferta_id: '', motivo: '', referencia: '' })
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    const r = await api(BASE).catch(() => null)
    if (r && r.estado === 200) {
      const items = r.datos.financiamientos || []
      setLista(items)
      if (!selId && items[0]) setSelId(items[0].financiamiento_id || items[0].id)
    }
  }, [selId])

  useEffect(() => { cargar() }, [cargar])

  useEffect(() => {
    if (!selId) { setComp(null); return }
    api(`${BASE}/${encodeURIComponent(selId)}/comparacion`).then((r) => {
      if (r.estado === 200) setComp(r.datos)
    }).catch(() => null)
  }, [selId, lista])

  async function crearNecesidad() {
    const ok = await ejecutar(
      `fin-nec:${intento.current}`,
      BASE,
      { titulo: nec.titulo.trim(), monto_necesario_clp: enteroPositivo(nec.monto), motivo: nec.motivo.trim() },
      () => 'Necesidad de financiamiento creada (expediente interno protegido).',
    )
    if (ok) { setNec({ titulo: '', monto: '', motivo: '' }); intento.current = crypto.randomUUID(); cargar() }
  }

  async function agregarOferta() {
    const ok = await ejecutar(
      `fin-ofe:${selId}:${Date.now()}`,
      `${BASE}/${encodeURIComponent(selId)}/ofertas`,
      {
        entidad: ofe.entidad.trim(), monto_clp: enteroPositivo(ofe.monto),
        plazo_meses: enteroPositivo(ofe.plazo), tasa_anual_bps: enteroPositivo(ofe.tasaBps, true),
        vigente_hasta: ofe.vigenteHasta,
      },
      () => 'Oferta registrada y comparada.',
    )
    if (ok) { setOfe({ entidad: '', monto: '', plazo: '24', tasaBps: '1200', vigenteHasta: '' }); cargar() }
  }

  async function decidir() {
    const ok = await ejecutar(
      `fin-dec:${selId}:${Date.now()}`,
      `${BASE}/${encodeURIComponent(selId)}/decision`,
      {
        decision: dec.decision, motivo: dec.motivo.trim(),
        ...(dec.oferta_id ? { oferta_id: dec.oferta_id } : {}),
        ...(dec.referencia.trim() ? { referencia_contable: dec.referencia.trim() } : {}),
      },
      () => 'Decisión humana registrada en el expediente.',
    )
    if (ok) cargar()
  }

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Financiamiento empresarial (RF-005 · SDD-18)</h2>
        <p className="chico">Expediente protegido por sociedad (simulación interna: nunca genera solicitudes externas ni contrata).</p>
        {puedeGestionar && (
          <div className="campos">
            <label>Título<input value={nec.titulo} onChange={(e) => setNec((x) => ({ ...x, titulo: e.target.value }))} placeholder="Ej.: Horno convector" /></label>
            <label>Monto necesario CLP<input inputMode="numeric" value={nec.monto} onChange={(e) => setNec((x) => ({ ...x, monto: e.target.value }))} /></label>
            <label>Motivo<input value={nec.motivo} onChange={(e) => setNec((x) => ({ ...x, motivo: e.target.value }))} /></label>
            <div><button className="primario" disabled={!necesidadFinanciamientoValida(nec)} onClick={crearNecesidad}>Registrar necesidad</button></div>
          </div>
        )}
      </section>

      {lista.length > 0 && (
        <section className="panel bloque">
          <h3>Expedientes y comparación de ofertas</h3>
          <label>Seleccionar expediente
            <select value={selId} onChange={(e) => setSelId(e.target.value)}>
              {lista.map((f) => {
                const id = f.financiamiento_id || f.id
                return <option key={id} value={id}>{f.titulo} · {pesos(f.monto_necesario_clp)} ({f.estado})</option>
              })}
            </select>
          </label>
          {puedeGestionar && selId && (
            <div className="campos">
              <label>Entidad<input value={ofe.entidad} onChange={(e) => setOfe((x) => ({ ...x, entidad: e.target.value }))} placeholder="Banco Sintético" /></label>
              <label>Monto CLP<input inputMode="numeric" value={ofe.monto} onChange={(e) => setOfe((x) => ({ ...x, monto: e.target.value }))} /></label>
              <label>Plazo (meses)<input inputMode="numeric" value={ofe.plazo} onChange={(e) => setOfe((x) => ({ ...x, plazo: e.target.value }))} /></label>
              <label>Tasa anual (bps, 1200=12%)<input inputMode="numeric" value={ofe.tasaBps} onChange={(e) => setOfe((x) => ({ ...x, tasaBps: e.target.value }))} /></label>
              <label>Vigente hasta<input type="date" value={ofe.vigenteHasta} onChange={(e) => setOfe((x) => ({ ...x, vigenteHasta: e.target.value }))} /></label>
              <div><button disabled={!ofertaFinanciamientoValida(ofe)} onClick={agregarOferta}>Agregar oferta</button></div>
            </div>
          )}
          {comp && comp.ofertas?.length > 0 && (
            <table className="tabla">
              <thead><tr><th>Entidad</th><th>Monto / plazo</th><th>Cuota ref.</th><th>Costo / $100</th><th>Vigente hasta</th></tr></thead>
              <tbody>
                {comp.ofertas.map((o) => (
                  <tr key={o.oferta_id}>
                    <td><strong>{o.entidad}</strong><div className="chico">{o.oferta_id}</div></td>
                    <td>{pesos(o.monto_clp)} · {o.plazo_meses} m</td>
                    <td>{pesos(o.cuota_mensual_ref_clp)}</td>
                    <td>{o.costo_por_100}</td>
                    <td>{o.vigente_hasta}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {esGerencia && comp && comp.estado === 'en_evaluacion' && (
            <div className="campos">
              <label>Decisión
                <select value={dec.decision} onChange={(e) => setDec((x) => ({ ...x, decision: e.target.value }))}>
                  <option value="aceptar">Aceptar oferta</option>
                  <option value="rechazar">Rechazar</option>
                </select>
              </label>
              {dec.decision === 'aceptar' && (
                <label>Oferta
                  <select value={dec.oferta_id} onChange={(e) => setDec((x) => ({ ...x, oferta_id: e.target.value }))}>
                    <option value="">Seleccionar…</option>
                    {(comp.ofertas || []).map((o) => <option key={o.oferta_id} value={o.oferta_id}>{o.entidad} ({pesos(o.monto_clp)})</option>)}
                  </select>
                </label>
              )}
              <label>Motivo<input value={dec.motivo} onChange={(e) => setDec((x) => ({ ...x, motivo: e.target.value }))} /></label>
              <label>Ref. contable<input value={dec.referencia} onChange={(e) => setDec((x) => ({ ...x, referencia: e.target.value }))} /></label>
              <div><button className="primario" disabled={!dec.motivo.trim()} onClick={decidir}>Registrar decisión</button></div>
            </div>
          )}
        </section>
      )}
    </div>
  )
}
