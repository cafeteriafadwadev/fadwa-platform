'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { enteroPositivo } from '../../lib/gestion.js'

const BASE = '/cafeteria/mercado'

// RF-076..RF-080, RF-083..RF-085 (SDD-14): competidores, fuentes gobernadas, tendencias, eventos locales y memoria.
export function PanelMercado({ sucursal, puedeGestionar, ejecutar }) {
  const [catalogo, setCatalogo] = useState({ competidores: [], fuentes: [] })
  const [tendencias, setTendencias] = useState(null)
  const [eventos, setEventos] = useState({ eventos: [], propuestas: [] })
  const [experimentos, setExperimentos] = useState([])
  const [experiencias, setExperiencias] = useState([])
  const [comp, setComp] = useState({ nombre: '', categoria: 'cafeteria', zona: 'Chillán', url_publica: '' })
  const [ev, setEv] = useState({ titulo: '', organizador: '', fecha_inicio: '' })
  const [propEv, setPropEv] = useState({ evento_id: '', titulo_actividad: '', aforo: '20', costo_fijo_clp: '60000', contribucion_unitaria_clp: '4000' })
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const [r1, r2, r3, r4, r5] = await Promise.all([
      api(`${BASE}/fuentes`).catch(() => null),
      api(`${BASE}/sucursales/${sucursal}/tendencias`).catch(() => null),
      api(`${BASE}/sucursales/${sucursal}/eventos`).catch(() => null),
      api(`/cafeteria/experimentos/sucursales/${sucursal}`).catch(() => null),
      api(`/cafeteria/memoria/experiencias?sucursal_id=${encodeURIComponent(sucursal)}`).catch(() => null),
    ])
    if (r1 && r1.estado === 200) setCatalogo(r1.datos)
    if (r2 && r2.estado === 200) setTendencias(r2.datos)
    if (r3 && r3.estado === 200) setEventos(r3.datos)
    if (r4 && r4.estado === 200) setExperimentos(r4.datos.experimentos || [])
    if (r5 && r5.estado === 200) setExperiencias(r5.datos.experiencias || [])
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  async function crearCompetidor() {
    const ok = await ejecutar(
      `mi-comp:${intento.current}`,
      `${BASE}/competidores`,
      { nombre: comp.nombre.trim(), categoria: comp.categoria.trim(), zona: comp.zona.trim(), ...(comp.url_publica.trim() ? { url_publica: comp.url_publica.trim() } : {}) },
      () => 'Competidor comercial registrado.',
    )
    if (ok) { setComp({ nombre: '', categoria: 'cafeteria', zona: 'Chillán', url_publica: '' }); intento.current = crypto.randomUUID(); cargar() }
  }

  async function crearEvento() {
    const ok = await ejecutar(
      `mi-ev:${Date.now()}`,
      `${BASE}/sucursales/${sucursal}/eventos`,
      { titulo: ev.titulo.trim(), organizador: ev.organizador.trim(), fecha_inicio: ev.fecha_inicio },
      () => 'Evento local registrado (zona America/Santiago).',
    )
    if (ok) { setEv({ titulo: '', organizador: '', fecha_inicio: '' }); cargar() }
  }

  async function proponerEvento() {
    const ok = await ejecutar(
      `mi-pe:${propEv.evento_id}:${Date.now()}`,
      `${BASE}/eventos/${encodeURIComponent(propEv.evento_id)}/propuestas`,
      {
        titulo_actividad: propEv.titulo_actividad.trim(),
        aforo: enteroPositivo(propEv.aforo),
        costo_fijo_clp: enteroPositivo(propEv.costo_fijo_clp, true),
        contribucion_unitaria_clp: enteroPositivo(propEv.contribucion_unitaria_clp),
      },
      (d) => (d.estado === 'bloqueada' ? `Bloqueada: ${d.motivo_bloqueo}` : `Propuesta creada (punto de equilibrio: ${d.punto_equilibrio} / aforo ${d.aforo}).`),
    )
    if (ok) cargar()
  }

  async function aprobarFuente(fid) {
    const ok = await ejecutar(`mi-ap:${fid}:${Date.now()}`, `${BASE}/fuentes/${encodeURIComponent(fid)}/aprobar`,
      { motivo: 'Revisión de cumplimiento aprobada' }, () => 'Fuente aprobada.')
    if (ok) cargar()
  }

  async function revocarFuente(fid) {
    const ok = await ejecutar(`mi-rev:${fid}:${Date.now()}`, `${BASE}/fuentes/${encodeURIComponent(fid)}/revocar`,
      { motivo: 'Revocada desde panel de gobernanza' }, () => 'Fuente revocada y texto purgado (hash preservado).')
    if (ok) cargar()
  }

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Competidores, fuentes y gobernanza (RF-076, RF-077, RF-085)</h2>
        <p className="chico">Solo objetivos comerciales (nunca perfiles personales). Quien registra una fuente no puede aprobarla.</p>
        {puedeGestionar && (
          <div className="campos">
            <label>Competidor<input value={comp.nombre} onChange={(e) => setComp((x) => ({ ...x, nombre: e.target.value }))} /></label>
            <label>Categoría<input value={comp.categoria} onChange={(e) => setComp((x) => ({ ...x, categoria: e.target.value }))} /></label>
            <label>Zona<input value={comp.zona} onChange={(e) => setComp((x) => ({ ...x, zona: e.target.value }))} /></label>
            <label>URL pública<input value={comp.url_publica} placeholder="https://..." onChange={(e) => setComp((x) => ({ ...x, url_publica: e.target.value }))} /></label>
            <div><button className="primario" disabled={!comp.nombre.trim()} onClick={crearCompetidor}>Registrar competidor</button></div>
          </div>
        )}
        <p className="chico">Competidores: <strong>{catalogo.competidores.length}</strong> · Fuentes: <strong>{catalogo.fuentes.length}</strong></p>
        {catalogo.fuentes.length > 0 && (
          <table className="tabla">
            <thead><tr><th>URL</th><th>Método</th><th>Estado</th><th>Vigencia</th><th /></tr></thead>
            <tbody>
              {catalogo.fuentes.map((f) => (
                <tr key={f.fuente_id}>
                  <td className="chico">{f.url}</td>
                  <td>{f.metodo}</td>
                  <td>{f.estado}</td>
                  <td>{f.vigencia_hasta}</td>
                  <td className="fila">
                    {puedeGestionar && f.estado === 'pendiente' && <button className="primario" onClick={() => aprobarFuente(f.fuente_id)}>Aprobar</button>}
                    {puedeGestionar && f.estado !== 'revocada' && <button onClick={() => revocarFuente(f.fuente_id)}>Revocar</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel bloque">
        <h3>Tendencias y cruce interno (RF-079)</h3>
        {!tendencias || tendencias.observaciones.length === 0
          ? <p className="chico">Sin señales aprobadas en el período. Las recomendaciones nunca modifican precios ni carta.</p>
          : (
            <table className="tabla">
              <thead><tr><th>Categoría / semana</th><th>Observación</th><th>Inferencia</th><th>Recomendación</th></tr></thead>
              <tbody>
                {tendencias.observaciones.map((o, idx) => (
                  <tr key={`${o.categoria}-${o.semana}`}>
                    <td><strong>{o.categoria}</strong><div className="chico">{o.semana}</div></td>
                    <td className="chico">{o.competidores_distintos} comp. · {o.publicaciones} posts · proxy {o.interaccion_proxy_total}</td>
                    <td className="chico">{tendencias.inferencias[idx]?.clasificacion} ({tendencias.inferencias[idx]?.nivel_evidencia})</td>
                    <td className="chico">{tendencias.recomendaciones[idx]?.accion_sugerida}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
      </section>

      <section className="panel bloque">
        <h3>Eventos locales y punto de equilibrio (RF-080)</h3>
        {puedeGestionar && (
          <div className="campos">
            <label>Título evento<input value={ev.titulo} onChange={(e) => setEv((x) => ({ ...x, titulo: e.target.value }))} /></label>
            <label>Organizador<input value={ev.organizador} onChange={(e) => setEv((x) => ({ ...x, organizador: e.target.value }))} /></label>
            <label>Inicio ISO<input type="datetime-local" value={ev.fecha_inicio} onChange={(e) => setEv((x) => ({ ...x, fecha_inicio: e.target.value }))} /></label>
            <div><button disabled={!ev.titulo.trim() || !ev.organizador.trim() || !ev.fecha_inicio} onClick={crearEvento}>Registrar evento</button></div>
          </div>
        )}
        {puedeGestionar && eventos.eventos.length > 0 && (
          <div className="campos" style={{ marginTop: '.5rem' }}>
            <label>Evento
              <select value={propEv.evento_id} onChange={(e) => setPropEv((x) => ({ ...x, evento_id: e.target.value }))}>
                <option value="">Seleccionar…</option>
                {eventos.eventos.filter((x) => x.estado === 'vigente').map((x) => <option key={x.evento_id} value={x.evento_id}>{x.titulo}</option>)}
              </select>
            </label>
            <label>Actividad Fadwa<input value={propEv.titulo_actividad} onChange={(e) => setPropEv((x) => ({ ...x, titulo_actividad: e.target.value }))} /></label>
            <label>Aforo<input inputMode="numeric" value={propEv.aforo} onChange={(e) => setPropEv((x) => ({ ...x, aforo: e.target.value }))} style={{ maxWidth: 80 }} /></label>
            <label>Costo fijo CLP<input inputMode="numeric" value={propEv.costo_fijo_clp} onChange={(e) => setPropEv((x) => ({ ...x, costo_fijo_clp: e.target.value }))} /></label>
            <label>Contrib./persona<input inputMode="numeric" value={propEv.contribucion_unitaria_clp} onChange={(e) => setPropEv((x) => ({ ...x, contribucion_unitaria_clp: e.target.value }))} /></label>
            <div><button className="primario" disabled={!propEv.evento_id || !propEv.titulo_actividad.trim()} onClick={proponerEvento}>Calcular y proponer</button></div>
          </div>
        )}
        {eventos.propuestas.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Actividad</th><th>Punto eq. / Aforo</th><th>Estado</th></tr></thead>
            <tbody>
              {eventos.propuestas.map((p) => (
                <tr key={p.propuesta_id}>
                  <td>{p.titulo_actividad}</td>
                  <td>{p.punto_equilibrio} / {p.aforo}</td>
                  <td className={p.estado === 'bloqueada' || p.estado === 'requiere_revision' ? 'alerta' : ''}>
                    {p.estado}{p.motivo_bloqueo ? ` (${p.motivo_bloqueo})` : ''}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <h3>Experimentos (RF-083) y Memoria institucional (RF-084)</h3>
        <p className="chico">
          Experimentos registrados en esta sucursal: <strong>{experimentos.length}</strong> · Experiencias y lecciones vigentes: <strong>{experiencias.length}</strong>.
        </p>
      </section>
    </div>
  )
}
