'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { pesos } from '../../lib/formato.js'
import { decimalEnRango, enteroPositivo, fuenteMercadoValida, senalMercadoValida } from '../../lib/gestion.js'

const BASE = '/cafeteria/mercado'

function fechaMasDias(dias) {
  return new Date(Date.now() + dias * 86400000).toISOString().slice(0, 10)
}

// RF-076..RF-080, RF-083..RF-085 (SDD-14): competidores, fuentes autorizadas (api_oficial/manual),
// observaciones, normalización y revisión de señales, tendencias, eventos locales y memoria.
export function PanelMercado({ sucursal, puedeGestionar, ejecutar }) {
  const [catalogo, setCatalogo] = useState({ competidores: [], fuentes: [] })
  const [observaciones, setObservaciones] = useState([])
  const [senales, setSenales] = useState([])
  const [tendencias, setTendencias] = useState(null)
  const [eventos, setEventos] = useState({ eventos: [], propuestas: [] })
  const [experimentos, setExperimentos] = useState([])
  const [experiencias, setExperiencias] = useState([])

  const [comp, setComp] = useState({ nombre: '', categoria: 'cafeteria', zona: 'Chillán', url_publica: '' })
  const [fuente, setFuente] = useState({
    competidor_id: '', url: '', metodo: 'api_oficial', responsable: 'Administración',
    licencia: 'Uso comercial autorizado', vigencia_hasta: fechaMasDias(180), cuota_diaria_items: '100',
  })
  const [obsForm, setObsForm] = useState({ fuente_id: '', enlace: '', texto: '', interacciones_proxy: '0' })
  const [senForm, setSenForm] = useState({
    observacion_id: '', categoria: 'cafeteria', producto_nombre: '', variante_tamano: '',
    precio_clp: '', canal: 'carta_web', tipo_precio: 'regular', confianza: '0.85',
  })
  const [ev, setEv] = useState({ titulo: '', organizador: '', fecha_inicio: '' })
  const [propEv, setPropEv] = useState({ evento_id: '', titulo_actividad: '', aforo: '20', costo_fijo_clp: '60000', contribucion_unitaria_clp: '4000' })
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const [r1, r2, r3, r4, r5, r6, r7] = await Promise.all([
      api(`${BASE}/fuentes`).catch(() => null),
      api(`${BASE}/sucursales/${sucursal}/tendencias`).catch(() => null),
      api(`${BASE}/sucursales/${sucursal}/eventos`).catch(() => null),
      api(`/cafeteria/experimentos/sucursales/${sucursal}`).catch(() => null),
      api(`/cafeteria/memoria/experiencias?sucursal_id=${encodeURIComponent(sucursal)}`).catch(() => null),
      api(`${BASE}/observaciones?limite=30`).catch(() => null),
      api(`${BASE}/senales?limite=30`).catch(() => null),
    ])
    if (r1 && r1.estado === 200) setCatalogo(r1.datos)
    if (r2 && r2.estado === 200) setTendencias(r2.datos)
    if (r3 && r3.estado === 200) setEventos(r3.datos)
    if (r4 && r4.estado === 200) setExperimentos(r4.datos.experimentos || [])
    if (r5 && r5.estado === 200) setExperiencias(r5.datos.experiencias || [])
    if (r6 && r6.estado === 200) setObservaciones(r6.datos.observaciones || [])
    if (r7 && r7.estado === 200) setSenales(r7.datos.senales || [])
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

  async function crearFuente() {
    if (!fuenteMercadoValida(fuente)) return
    const cuota = enteroPositivo(fuente.cuota_diaria_items) || 100
    const ok = await ejecutar(
      `mi-fnt:${fuente.competidor_id}:${Date.now()}`,
      `${BASE}/fuentes`,
      {
        competidor_id: fuente.competidor_id,
        url: fuente.url.trim(),
        metodo: fuente.metodo,
        responsable: fuente.responsable.trim(),
        licencia: fuente.licencia.trim(),
        uso_comercial: true,
        cuota_diaria_items: cuota,
        vigencia_hasta: fuente.vigencia_hasta,
      },
      () => 'Fuente registrada en estado pendiente (debe aprobarla otra persona).',
    )
    if (ok) { setFuente((x) => ({ ...x, url: '' })); cargar() }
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

  async function sincronizarFuente(fid) {
    const ok = await ejecutar(`mi-sync:${fid}:${Date.now()}`, `${BASE}/fuentes/${encodeURIComponent(fid)}/sincronizar`,
      {}, (d) => `Sincronización oficial: ${d.estado} (${d.items_nuevos ?? 0} nuevos, ${d.items_duplicados ?? 0} duplicados).`)
    if (ok) cargar()
  }

  async function cargarObservacion() {
    if (!obsForm.fuente_id || !obsForm.texto.trim()) return
    const inter = enteroPositivo(obsForm.interacciones_proxy, true) ?? 0
    const ok = await ejecutar(
      `mi-rec:${obsForm.fuente_id}:${Date.now()}`,
      `${BASE}/fuentes/${encodeURIComponent(obsForm.fuente_id)}/recolectar`,
      {
        items: [{
          texto: obsForm.texto.trim(),
          enlace: obsForm.enlace.trim() || undefined,
          interacciones_proxy: inter,
        }],
      },
      (d) => `Recolección registrada (${d.items_nuevos ?? 0} nuevos, ${d.sospechosos_inyeccion ?? 0} sospechosos).`,
    )
    if (ok) { setObsForm((x) => ({ ...x, enlace: '', texto: '', interacciones_proxy: '0' })); cargar() }
  }

  async function crearSenal() {
    if (!senalMercadoValida(senForm)) return
    const precio = String(senForm.precio_clp).trim() === '' ? null : enteroPositivo(senForm.precio_clp)
    const conf = decimalEnRango(senForm.confianza, 0, 1)
    const ok = await ejecutar(
      `mi-sen:${senForm.observacion_id}:${Date.now()}`,
      `${BASE}/senales`,
      {
        observacion_id: senForm.observacion_id,
        salida_ia: {
          categoria: senForm.categoria.trim(),
          producto_nombre: senForm.producto_nombre.trim(),
          variante_tamano: senForm.variante_tamano.trim() || null,
          precio_clp: precio,
          moneda: 'CLP',
          impuestos_incluidos: true,
          canal: senForm.canal.trim() || 'carta_web',
          tipo_precio: senForm.tipo_precio,
          vigencia_texto: null,
          vigencia_verificable: false,
          fecha_senal: new Date().toISOString().slice(0, 10),
          enlace: null,
          extractor_version: 'ui-manual-1.0',
          confianza: conf,
        },
      },
      (d) => `Señal ${d.senal_id || ''} registrada (${d.estado_revision || 'procesada'}).`,
    )
    if (ok) { setSenForm((x) => ({ ...x, producto_nombre: '', variante_tamano: '', precio_clp: '' })); cargar() }
  }

  async function revisarSenal(sid, aprobar) {
    const ok = await ejecutar(
      `mi-revsen:${sid}:${aprobar}:${Date.now()}`,
      `${BASE}/senales/${encodeURIComponent(sid)}/revision`,
      { aprobar, motivo: aprobar ? 'Validación comercial humana' : 'Descartada en revisión humana' },
      () => `Señal ${sid} ${aprobar ? 'aprobada' : 'rechazada'}.`,
    )
    if (ok) cargar()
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

  const fuentesAprobadas = catalogo.fuentes.filter((f) => f.estado === 'aprobada')

  return (
    <div className="bloque">
      <div className="aviso" role="note">
        <strong>Gobernanza RF-085:</strong> solo se admiten fuentes comerciales autorizadas (<code>api_oficial</code> HTTPS o carga <code>manual</code>).
        El scraping no autorizado de perfiles personales / OSINTgram está bloqueado por política de cumplimiento.
      </div>

      <section className="panel bloque">
        <h2>Competidores y fuentes gobernadas (RF-076, RF-077, RF-085)</h2>
        {puedeGestionar && (
          <div className="campos">
            <label>Competidor<input value={comp.nombre} onChange={(e) => setComp((x) => ({ ...x, nombre: e.target.value }))} /></label>
            <label>Categoría<input value={comp.categoria} onChange={(e) => setComp((x) => ({ ...x, categoria: e.target.value }))} /></label>
            <label>Zona<input value={comp.zona} onChange={(e) => setComp((x) => ({ ...x, zona: e.target.value }))} /></label>
            <label>URL pública<input value={comp.url_publica} placeholder="https://..." onChange={(e) => setComp((x) => ({ ...x, url_publica: e.target.value }))} /></label>
            <div><button className="primario" disabled={!comp.nombre.trim()} onClick={crearCompetidor}>Registrar competidor</button></div>
          </div>
        )}

        {puedeGestionar && catalogo.competidores.length > 0 && (
          <div className="campos" style={{ marginTop: '.5rem' }}>
            <label>Competidor
              <select value={fuente.competidor_id} onChange={(e) => setFuente((x) => ({ ...x, competidor_id: e.target.value }))}>
                <option value="">Seleccionar…</option>
                {catalogo.competidores.map((c) => <option key={c.competidor_id} value={c.competidor_id}>{c.nombre} ({c.zona})</option>)}
              </select>
            </label>
            <label>URL HTTPS comercial<input value={fuente.url} placeholder="https://..." onChange={(e) => setFuente((x) => ({ ...x, url: e.target.value }))} /></label>
            <label>Método
              <select value={fuente.metodo} onChange={(e) => setFuente((x) => ({ ...x, metodo: e.target.value }))}>
                <option value="api_oficial">API oficial (JSON/Graph)</option>
                <option value="manual">Carga manual curada</option>
              </select>
            </label>
            <label>Licencia<input value={fuente.licencia} onChange={(e) => setFuente((x) => ({ ...x, licencia: e.target.value }))} /></label>
            <label>Vigencia<input type="date" value={fuente.vigencia_hasta} onChange={(e) => setFuente((x) => ({ ...x, vigencia_hasta: e.target.value }))} /></label>
            <div><button className="primario" disabled={!fuenteMercadoValida(fuente)} onClick={crearFuente}>Registrar fuente</button></div>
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
                    {puedeGestionar && f.estado === 'aprobada' && f.metodo === 'api_oficial' && <button className="primario" onClick={() => sincronizarFuente(f.fuente_id)}>Sincronizar API</button>}
                    {puedeGestionar && f.estado !== 'revocada' && <button onClick={() => revocarFuente(f.fuente_id)}>Revocar</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel bloque">
        <h3>Observaciones y señales comerciales (RF-077, RF-078)</h3>
        {puedeGestionar && fuentesAprobadas.length > 0 && (
          <div className="campos">
            <label>Fuente aprobada
              <select value={obsForm.fuente_id} onChange={(e) => setObsForm((x) => ({ ...x, fuente_id: e.target.value }))}>
                <option value="">Seleccionar…</option>
                {fuentesAprobadas.map((f) => <option key={f.fuente_id} value={f.fuente_id}>{f.url} ({f.metodo})</option>)}
              </select>
            </label>
            <label>Texto comercial observado<input value={obsForm.texto} placeholder="Ej. Iced Latte Grande $3.800" onChange={(e) => setObsForm((x) => ({ ...x, texto: e.target.value }))} /></label>
            <label>Enlace<input value={obsForm.enlace} placeholder="https://..." onChange={(e) => setObsForm((x) => ({ ...x, enlace: e.target.value }))} /></label>
            <label>Interacciones proxy<input inputMode="numeric" value={obsForm.interacciones_proxy} onChange={(e) => setObsForm((x) => ({ ...x, interacciones_proxy: e.target.value }))} style={{ maxWidth: 90 }} /></label>
            <div><button className="primario" disabled={!obsForm.fuente_id || !obsForm.texto.trim()} onClick={cargarObservacion}>Registrar observación</button></div>
          </div>
        )}

        {puedeGestionar && observaciones.length > 0 && (
          <div className="campos" style={{ marginTop: '.5rem' }}>
            <label>Observación
              <select value={senForm.observacion_id} onChange={(e) => setSenForm((x) => ({ ...x, observacion_id: e.target.value }))}>
                <option value="">Seleccionar…</option>
                {observaciones.filter((o) => !o.purgado_por_revocacion).map((o) => (
                  <option key={o.observacion_id} value={o.observacion_id}>
                    {o.observacion_id.slice(0, 12)} · {(o.texto_minimo || '').slice(0, 45)}
                  </option>
                ))}
              </select>
            </label>
            <label>Categoría<input value={senForm.categoria} onChange={(e) => setSenForm((x) => ({ ...x, categoria: e.target.value }))} /></label>
            <label>Producto<input value={senForm.producto_nombre} onChange={(e) => setSenForm((x) => ({ ...x, producto_nombre: e.target.value }))} /></label>
            <label>Tamaño<input value={senForm.variante_tamano} placeholder="Opcional" onChange={(e) => setSenForm((x) => ({ ...x, variante_tamano: e.target.value }))} /></label>
            <label>Precio CLP<input inputMode="numeric" value={senForm.precio_clp} placeholder="Vacío = sin precio" onChange={(e) => setSenForm((x) => ({ ...x, precio_clp: e.target.value }))} /></label>
            <label>Tipo
              <select value={senForm.tipo_precio} onChange={(e) => setSenForm((x) => ({ ...x, tipo_precio: e.target.value }))}>
                <option value="regular">Regular</option>
                <option value="promocional">Promocional</option>
                <option value="combo">Combo</option>
              </select>
            </label>
            <label>Confianza (0–1)<input value={senForm.confianza} onChange={(e) => setSenForm((x) => ({ ...x, confianza: e.target.value }))} style={{ maxWidth: 80 }} /></label>
            <div><button className="primario" disabled={!senalMercadoValida(senForm)} onClick={crearSenal}>Normalizar señal</button></div>
          </div>
        )}

        {senales.length === 0 ? <p className="chico">Sin señales normalizadas todavía.</p> : (
          <table className="tabla">
            <thead><tr><th>Producto</th><th>Categoría / Tipo</th><th>Precio</th><th>Confianza / Estado</th><th /></tr></thead>
            <tbody>
              {senales.map((s) => (
                <tr key={s.senal_id}>
                  <td><strong>{s.producto_nombre}</strong>{s.variante_tamano ? ` (${s.variante_tamano})` : ''}</td>
                  <td className="chico">{s.categoria} · {s.tipo_precio}</td>
                  <td>{s.precio_clp != null ? pesos(s.precio_clp) : 'No informado'}</td>
                  <td className={s.estado_revision === 'pendiente' ? 'alerta' : ''}>{s.confianza} · {s.estado_revision}</td>
                  <td className="fila">
                    {puedeGestionar && s.estado_revision === 'pendiente' && (
                      <>
                        <button className="primario" onClick={() => revisarSenal(s.senal_id, true)}>Aprobar</button>
                        <button onClick={() => revisarSenal(s.senal_id, false)}>Rechazar</button>
                      </>
                    )}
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
