'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { fechaChile } from '../../lib/formato.js'

const BASE = '/cafeteria/catalogo/ciclo-vida'

// RF-073 / SDD-10 (CA-10.01): detección de inactividad, archivo lógico (temporal/discontinuado) sin borrar
// historia, bloqueo ante recetas vigentes u órdenes abiertas, y reactivación autorizada.
export function CicloVida({ ejecutar }) {
  const [ventana, setVentana] = useState('90')
  const [tipo, setTipo] = useState('')
  const [reporte, setReporte] = useState(null)
  const [hist, setHist] = useState(null)
  const [clasif, setClasif] = useState({})
  const [justif, setJustif] = useState({})
  const [motivoDec, setMotivoDec] = useState({})
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    const v = Number(ventana)
    if (!Number.isInteger(v) || v < 1 || v > 3650) return
    const q = new URLSearchParams({ ventana_dias: String(v), ...(tipo ? { tipo_item: tipo } : {}) })
    const [r1, r2] = await Promise.all([
      api(`${BASE}/candidatos?${q}`).catch(() => null),
      api(`${BASE}/historial`).catch(() => null),
    ])
    if (r1 && r1.estado === 200) setReporte(r1.datos)
    if (r2 && r2.estado === 200) setHist(r2.datos)
  }, [ventana, tipo])

  useEffect(() => { cargar() }, [cargar])

  async function proponer(it) {
    const key = `${it.tipo_item}:${it.item_id}`
    const c = clasif[key] || 'discontinuado'
    const j = (justif[key] || '').trim()
    const ok = await ejecutar(
      `cv-prop:${key}:${intento.current}`,
      `${BASE}/propuestas`,
      { tipo_item: it.tipo_item, item_id: it.item_id, clasificacion: c, justificacion: j, ventana_dias: Number(ventana) },
      () => `Propuesta de archivo lógico (${c}) creada para ${it.nombre}.`,
    )
    if (ok) { intento.current = crypto.randomUUID(); cargar() }
  }

  async function decidir(p, aprobar) {
    const mot = (motivoDec[p.propuesta_id] || '').trim()
    const ok = await ejecutar(
      `cv-dec:${p.propuesta_id}:${aprobar}:${Date.now()}`,
      `${BASE}/propuestas/${encodeURIComponent(p.propuesta_id)}/decision`,
      { aprobar, motivo: mot },
      () => (aprobar ? `${p.item_id} archivado lógicamente (historia intacta).` : `Propuesta ${p.propuesta_id} rechazada.`),
    )
    if (ok) cargar()
  }

  async function reactivar(it) {
    const key = `${it.tipo_item}:${it.item_id}`
    const mot = (justif[key] || 'Reactivación autorizada desde panel').trim()
    const ok = await ejecutar(
      `cv-reac:${key}:${Date.now()}`,
      `${BASE}/reactivaciones`,
      { tipo_item: it.tipo_item, item_id: it.item_id, motivo: mot },
      () => `${it.nombre} reactivado y vigente nuevamente.`,
    )
    if (ok) cargar()
  }

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Ciclo de vida del catálogo y discontinuación (RF-073 · SDD-10)</h2>
        <p className="chico">
          Detecta productos e insumos sin compras ni ventas en ventana configurable (propuesta inicial 90 días; no es política
          aprobada). Nunca borra registros ni archiva insumos con recetas vigentes u órdenes abiertas.
        </p>
        <div className="campos">
          <label>
            Ventana de inactividad (días)
            <input inputMode="numeric" value={ventana} onChange={(e) => setVentana(e.target.value)} style={{ maxWidth: 110 }} />
          </label>
          <label>
            Tipo
            <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
              <option value="">Productos e insumos</option>
              <option value="producto">Solo productos</option>
              <option value="insumo">Solo insumos</option>
            </select>
          </label>
          <div><button onClick={cargar}>Evaluar</button></div>
        </div>
        {reporte && (
          <table className="tabla">
            <thead>
              <tr><th>Ítem</th><th>Estado</th><th>Últ. venta / compra / stock</th><th>Dependencias</th><th>Acción</th></tr>
            </thead>
            <tbody>
              {reporte.items.map((it) => {
                const key = `${it.tipo_item}:${it.item_id}`
                return (
                  <tr key={key}>
                    <td><strong>{it.nombre}</strong><div className="chico">{it.tipo_item} · {it.item_id}</div></td>
                    <td>{it.activo ? 'Vigente' : `Archivado (${it.clasificacion})`}</td>
                    <td className="chico">
                      Venta: {it.ultima_venta_en ? fechaChile(it.ultima_venta_en) : 'sin ventas'}<br />
                      Compra: {it.ultima_compra_en || '—'} · Stock: {it.stock_actual ?? '—'}
                    </td>
                    <td className="chico">
                      {it.bloqueos.length ? <span className="alerta">{it.bloqueos.join(', ')}</span> : 'Sin bloqueos'}
                      {it.recetas_activas?.length > 0 && <div>Recetas: {it.recetas_activas.map((r) => r.producto_id).join(', ')}</div>}
                      {it.ordenes_abiertas?.length > 0 && <div>Órdenes: {it.ordenes_abiertas.map((o) => o.orden_id).join(', ')}</div>}
                    </td>
                    <td>
                      {it.activo ? (
                        <div className="bloque">
                          <div className="fila">
                            <select value={clasif[key] || 'discontinuado'} onChange={(e) => setClasif((x) => ({ ...x, [key]: e.target.value }))}>
                              <option value="discontinuado">Discontinuado</option>
                              <option value="temporal">Temporal</option>
                            </select>
                            <input placeholder="Justificación (≥5)" value={justif[key] || ''}
                              onChange={(e) => setJustif((x) => ({ ...x, [key]: e.target.value }))} style={{ maxWidth: 160 }} />
                            <button disabled={(justif[key] || '').trim().length < 5} onClick={() => proponer(it)}>Proponer</button>
                          </div>
                        </div>
                      ) : (
                        <div className="fila">
                          <input placeholder="Motivo reactivación (≥5)" value={justif[key] || ''}
                            onChange={(e) => setJustif((x) => ({ ...x, [key]: e.target.value }))} style={{ maxWidth: 170 }} />
                          <button className="primario" onClick={() => reactivar(it)}>Reactivar</button>
                        </div>
                      )}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </section>

      {hist && hist.propuestas?.length > 0 && (
        <section className="panel">
          <h3>Propuestas de archivo lógico</h3>
          <table className="tabla">
            <thead><tr><th>Propuesta</th><th>Ítem</th><th>Clasificación</th><th>Estado</th><th>Decisión</th></tr></thead>
            <tbody>
              {hist.propuestas.map((p) => (
                <tr key={p.propuesta_id}>
                  <td className="chico">{p.propuesta_id}<br />{fechaChile(p.creado_en)}</td>
                  <td>{p.tipo_item}: <strong>{p.item_id}</strong><div className="chico">{p.justificacion}</div></td>
                  <td>{p.clasificacion_propuesta}</td>
                  <td>{p.estado}</td>
                  <td>
                    {p.estado === 'propuesta' ? (
                      <div className="fila">
                        <input placeholder="Motivo (≥5)" value={motivoDec[p.propuesta_id] || ''}
                          onChange={(e) => setMotivoDec((x) => ({ ...x, [p.propuesta_id]: e.target.value }))} style={{ maxWidth: 150 }} />
                        <button className="primario" disabled={(motivoDec[p.propuesta_id] || '').trim().length < 5}
                          onClick={() => decidir(p, true)}>Aprobar</button>
                        <button disabled={(motivoDec[p.propuesta_id] || '').trim().length < 5}
                          onClick={() => decidir(p, false)}>Rechazar</button>
                      </div>
                    ) : <span className="chico">{p.motivo_decision || '—'}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </div>
  )
}
