'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { cantidad, cantidadPositiva, enUbicacion, NOMBRE_MOVIMIENTO, mesAnterior } from '../../lib/bodega.js'
import { pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/inventario'
const FECHA = new Intl.DateTimeFormat('es-CL', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Santiago' })

function useDatos(ruta) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState('')
  const cargar = useCallback(async () => {
    if (!ruta) return
    try {
      const r = await api(ruta)
      if (r.estado === 200) { setDatos(r.datos); setError('') } else setError(mensajeError(r.estado, r.datos))
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [ruta])
  useEffect(() => { cargar() }, [cargar])
  return [datos, error, cargar]
}

function ElegirInsumo({ insumos, valor, alCambiar, etiqueta = 'Insumo' }) {
  return (
    <label>{etiqueta}
      <select value={valor} onChange={(e) => alCambiar(e.target.value)}>
        <option value="">Elegir…</option>
        {insumos.map((i) => <option key={i.insumo_id} value={i.insumo_id}>{i.nombre}</option>)}
      </select>
    </label>
  )
}

// Bodega y cocina (INV, ADR-0015): cada una con su saldo. Llevar algo de la bodega a la cocina lo resta de una
// y lo suma a la otra; el inventario total no cambia. El consumo se descuenta al vender, en la cocina.
export function BodegaYTraslados({ sucursal, roles, ejecutar }) {
  const [datos, error, cargar] = useDatos(sucursal && `${BASE}/${sucursal}`)
  const [movs, , cargarMovs] = useDatos(sucursal && `${BASE}/${sucursal}/movimientos?tipo=traslados`)
  const puede = (...lista) => lista.some((r) => roles.includes(r))

  async function hacer(...args) {
    const ok = await ejecutar(...args)
    if (ok) { await cargar(); await cargarMovs() }
    return ok
  }

  if (error && !datos) return <div className="aviso error" role="alert">{error}</div>
  if (!datos) return <p className="chico">Cargando…</p>
  const conAlgo = datos.productos.filter((p) => Number(enUbicacion(p, 'almacen').saldo) !== 0 || p.guardado)
  const corrige = puede('administracion')
  // Traslados con sus dos movimientos: se muestra la entrada en el destino.
  const traslados = (movs || []).filter((m) => Number(m.cantidad) > 0)
  return (
    <div className="bloque">
      {puede('caja', 'produccion', 'bodega', 'administracion', 'compras') && (
        <Trasladar sucursal={sucursal} productos={datos.productos} ubicaciones={datos.ubicaciones} corrige={corrige} hacer={hacer} />
      )}
      <section className="panel">
        <h2>Lo que hay en la bodega</h2>
        <p className="chico">Lo comprado entra aquí al registrar «Recibir mercadería». Sale solo cuando alguien lo lleva a la cocina o se da de baja.</p>
        {conAlgo.length === 0 && <p className="chico">La bodega está vacía.</p>}
        {conAlgo.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Insumo</th><th>En bodega</th><th>En cocina</th><th>Total</th></tr></thead>
            <tbody>
              {conAlgo.map((p) => {
                const b = enUbicacion(p, 'almacen')
                return (
                  <tr key={p.insumo_id}>
                    <td>{p.nombre}
                      {Number(b.saldo) - Number(b.disponible) > 0 && <div className="alerta chico">Vencido o bloqueado: {cantidad(Number(b.saldo) - Number(b.disponible), p.unidad)}</div>}
                      {Number(b.saldo) < 0 && <div className="aviso error chico">Salió más de lo que había anotado: cuenten la bodega.</div>}</td>
                    <td>{cantidad(b.saldo, p.unidad)}</td>
                    <td>{cantidad(enUbicacion(p, 'operativa').saldo, p.unidad)}</td>
                    <td>{cantidad(p.saldo, p.unidad)}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </section>
      <section className="panel">
        <h2>Traslados</h2>
        {traslados.length === 0 && <p className="chico">No hay traslados en los últimos 30 días.</p>}
        {traslados.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Fecha</th><th>Insumo</th><th>Cantidad</th><th>Desde → hacia</th><th>Quién</th>{corrige && <th />}</tr></thead>
            <tbody>
              {traslados.map((m) => (
                <tr key={m.id}>
                  <td>{FECHA.format(new Date(m.creado_en))}</td>
                  <td>{m.nombre}{m.motivo && <div className="chico">{m.motivo}</div>}
                    {m.excepcional && <div className="alerta chico">Corrección autorizada</div>}
                    {m.anula_a && <div className="chico">Anula un traslado anterior</div>}
                    {m.anulado && <div className="alerta chico">Anulado</div>}</td>
                  <td>{cantidad(m.cantidad, m.unidad)}</td>
                  <td>{m.origen} → {m.destino}</td>
                  <td>{m.usuario}</td>
                  {corrige && <td>{!m.anulado && !m.anula_a && <Anular traslado={m} hacer={hacer} />}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {puede('administracion', 'gerencia') && <QueSeGuarda productos={datos.productos} hacer={hacer} />}
    </div>
  )
}

function Trasladar({ sucursal, productos, ubicaciones, corrige, hacer }) {
  const almacen = ubicaciones.find((u) => u.tipo === 'almacen' && u.principal) || {}
  const operativa = ubicaciones.find((u) => u.tipo === 'operativa' && u.principal) || {}
  const [insumo, setInsumo] = useState('')
  const [cuanto, setCuanto] = useState('')
  const [medida, setMedida] = useState('envases')
  const [nota, setNota] = useState('')
  const [origen, setOrigen] = useState(almacen.ubicacion_id || '')
  const [destino, setDestino] = useState(operativa.ubicacion_id || '')
  const [excepcional, setExcepcional] = useState(false)
  const [ocupado, setOcupado] = useState(false)
  const intento = useRef(crypto.randomUUID())
  const elegido = productos.find((p) => p.insumo_id === insumo)
  const contenido = elegido ? Number(elegido.contenido_envase) : 1
  const n = cantidadPositiva(cuanto)
  const enOrigen = elegido && (elegido.ubicaciones.find((u) => u.ubicacion_id === origen) || {})
  const pide = n === null ? 0 : (contenido !== 1 && medida === 'envases' ? n * contenido : n)
  const sobra = enOrigen && pide > Math.max(Number(enOrigen.disponible), 0)
  const nombreDe = (id) => (ubicaciones.find((u) => u.ubicacion_id === id) || {}).nombre || id

  async function trasladar() {
    setOcupado(true)
    const cuerpo = { insumo_id: insumo, cantidad: n, en_envases: contenido !== 1 && medida === 'envases', nota: nota.trim() || null,
      origen_id: origen, destino_id: destino, excepcional: sobra && excepcional }
    const ok = await hacer(`traslado:${intento.current}:${JSON.stringify(cuerpo)}`, `${BASE}/${sucursal}/traslados`, cuerpo,
      (d) => `Anotado: ${cantidad(d.cantidad, elegido.unidad)} de ${elegido.nombre} pasaron de ${nombreDe(origen)} a ${nombreDe(destino)}. En ${nombreDe(origen).toLowerCase()} quedan ${cantidad(d.queda_en_origen, elegido.unidad)}.`)
    if (ok) { intento.current = crypto.randomUUID(); setInsumo(''); setCuanto(''); setNota(''); setExcepcional(false) }
    setOcupado(false)
  }

  return (
    <section className="panel">
      <h2>Llevar de la bodega a la cocina</h2>
      <p className="chico">Anota aquí lo que sacas de la bodega. Queda con tu nombre y la hora. No cambia el inventario total.</p>
      <div className="campos">
        <ElegirInsumo insumos={productos} valor={insumo} alCambiar={setInsumo} />
        <label>Cuánto<input inputMode="decimal" value={cuanto} onChange={(e) => setCuanto(e.target.value)} /></label>
        {elegido && contenido !== 1 && (
          <label>Medida
            <select value={medida} onChange={(e) => setMedida(e.target.value)}>
              <option value="envases">Envases de {cantidad(contenido, elegido.unidad)}</option>
              <option value="unidad">{cantidad(1, elegido.unidad).replace(/^1 /, '')} sueltos</option>
            </select>
          </label>
        )}
        {corrige && ubicaciones.length > 0 && (
          <>
            <label>Desde
              <select value={origen} onChange={(e) => setOrigen(e.target.value)}>
                {ubicaciones.map((u) => <option key={u.ubicacion_id} value={u.ubicacion_id}>{u.nombre}</option>)}
              </select>
            </label>
            <label>Hacia
              <select value={destino} onChange={(e) => setDestino(e.target.value)}>
                {ubicaciones.map((u) => <option key={u.ubicacion_id} value={u.ubicacion_id}>{u.nombre}</option>)}
              </select>
            </label>
          </>
        )}
        <label>{sobra ? 'Motivo de la corrección' : 'Nota (opcional)'}<input maxLength={300} value={nota} onChange={(e) => setNota(e.target.value)} /></label>
        <button className="primario" disabled={ocupado || !elegido || n === null || origen === destino || (sobra && !(corrige && excepcional && nota.trim().length >= 10))}
          onClick={trasladar}>Anotar</button>
      </div>
      {enOrigen && <p className="chico">En {nombreDe(origen).toLowerCase()} hay {cantidad(enOrigen.disponible, elegido.unidad)} disponibles.</p>}
      {sobra && !corrige && <p className="alerta chico">No hay tanto en {nombreDe(origen).toLowerCase()}. Si de verdad lo sacaste, avisa a administración para que cuente la bodega.</p>}
      {sobra && corrige && (
        <label className="fila chico"><input type="checkbox" style={{ width: 'auto' }} checked={excepcional} onChange={(e) => setExcepcional(e.target.checked)} />
          Autorizo trasladar más de lo disponible (corrección; escribe el motivo, al menos 10 letras)</label>
      )}
    </section>
  )
}

function Anular({ traslado, hacer }) {
  const [motivo, setMotivo] = useState('')
  return (
    <div className="fila">
      <input aria-label={`Motivo para anular el traslado de ${traslado.nombre}`} placeholder="Motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} style={{ maxWidth: 180 }} />
      <button disabled={motivo.trim().length < 10} onClick={() => hacer(`anular:${traslado.traslado_id}`, `${BASE}/traslados/${traslado.traslado_id}/anulacion`,
        { motivo: motivo.trim() }, 'Traslado anulado: lo trasladado volvió a su lugar.')}>Anular</button>
    </div>
  )
}

function QueSeGuarda({ productos, hacer }) {
  return (
    <section className="panel">
      <h2>Qué se guarda en la bodega</h2>
      <p className="chico">Lo marcado entra a la bodega al recibirlo; lo demás (frutas, verduras, masa de fajitas) entra directo a la cocina. Al recibir se puede elegir otro lugar.</p>
      <div className="campos">
        {productos.map((p) => (
          <label key={p.insumo_id} className="fila">
            <input type="checkbox" style={{ width: 'auto' }} checked={p.guardado}
              onChange={() => hacer(`guardado:${crypto.randomUUID()}`, `${BASE}/insumos/${p.insumo_id}/guardado`, { guardado: !p.guardado },
                p.guardado ? `${p.nombre} entrará a la cocina.` : `${p.nombre} entrará a la bodega.`)} />
            {p.nombre}
          </label>
        ))}
      </div>
    </section>
  )
}

// Reportes (INV §9): inventario y valorización por ubicación, movimientos, traslados, consumos, mermas y ajustes,
// diferencias del mes y bajas de insumos. Todo se puede descargar para Excel.
export function Reportes({ sucursal, roles, ejecutar }) {
  const hoy = new Date()
  const [periodo, setPeriodo] = useState(mesAnterior(hoy, true))
  const [tipo, setTipo] = useState('')
  const [ubicacion, setUbicacion] = useState('')
  const [datos, error, cargar] = useDatos(sucursal && `${BASE}/${sucursal}`)
  const filtro = new URLSearchParams({ ...(tipo && { tipo }), ...(ubicacion && { ubicacion }) }).toString()
  const [movs] = useDatos(sucursal && datos && `${BASE}/${sucursal}/movimientos${filtro ? `?${filtro}` : ''}`)
  const [dif, , cargarDif] = useDatos(sucursal && `${BASE}/${sucursal}/diferencias/${periodo.anio}/${periodo.mes}`)
  const administra = roles.includes('administracion')

  async function hacer(...args) {
    const ok = await ejecutar(...args)
    if (ok) { await cargar(); await cargarDif() }
    return ok
  }

  if (error && !datos) return <div className="aviso error" role="alert">{error}</div>
  if (!datos) return <p className="chico">Cargando…</p>
  const v = datos.valor
  return (
    <div className="bloque">
      <section className="panel">
        <h2>Inventario por ubicación</h2>
        {v && <p>Valor total: <strong>{pesos(v.total_clp)}</strong> · {datos.ubicaciones.map((u) => `${u.nombre} ${pesos(v.por_ubicacion[u.ubicacion_id])}`).join(' · ')}
          {v.sin_precio > 0 && <span className="chico"> ({v.sin_precio} insumo(s) sin precio conocido no suman)</span>}</p>}
        <p className="chico">Valorizado con el último precio de compra, solo para gestión.</p>
        <table className="tabla">
          <thead><tr><th>Insumo</th>{datos.ubicaciones.map((u) => <th key={u.ubicacion_id}>{u.nombre}</th>)}<th>Total</th>{v && <th>Valor</th>}</tr></thead>
          <tbody>
            {datos.productos.filter((p) => Number(p.saldo) !== 0 || p.ubicaciones.some((u) => Number(u.saldo) !== 0)).map((p) => (
              <tr key={p.insumo_id}>
                <td>{p.nombre}<div className="chico">{p.insumo_id}{p.ultima_recepcion && ` · recibido ${p.ultima_recepcion}`}{p.proximo_vencimiento && ` · vence ${p.proximo_vencimiento}`}</div></td>
                {p.ubicaciones.map((u) => <td key={u.ubicacion_id}>{cantidad(u.saldo, p.unidad)}</td>)}
                <td>{cantidad(p.saldo, p.unidad)}</td>
                {v && <td>{p.valor_clp === null ? 'sin precio' : pesos(p.valor_clp)}</td>}
              </tr>
            ))}
          </tbody>
        </table>
        <a className="enlace" href={urlApi(`${BASE}/${sucursal}/reportes/inventario.csv`)} download>Descargar para Excel</a>
      </section>
      <section className="panel">
        <h2>Movimientos de los últimos 30 días</h2>
        <div className="campos">
          <label>Qué
            <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
              <option value="">Todos</option>
              <option value="ingresos">Ingresos (compras recibidas)</option>
              <option value="traslados">Traslados bodega ↔ cocina</option>
              <option value="consumos">Consumos por ventas</option>
              <option value="mermas">Mermas y bajas</option>
              <option value="ajustes">Ajustes por conteo</option>
            </select>
          </label>
          <label>Dónde
            <select value={ubicacion} onChange={(e) => setUbicacion(e.target.value)}>
              <option value="">Bodega y cocina</option>
              {datos.ubicaciones.map((u) => <option key={u.ubicacion_id} value={u.ubicacion_id}>{u.nombre}</option>)}
            </select>
          </label>
        </div>
        {movs && movs.length === 0 && <p className="chico">No hay movimientos.</p>}
        {movs && movs.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Fecha</th><th>Insumo</th><th>Dónde</th><th>Qué pasó</th><th>Cantidad</th><th>Queda ahí</th><th>Quién</th></tr></thead>
            <tbody>
              {movs.map((m) => (
                <tr key={m.id}>
                  <td>{FECHA.format(new Date(m.creado_en))}</td>
                  <td>{m.nombre}</td>
                  <td>{m.ubicacion}</td>
                  <td>{NOMBRE_MOVIMIENTO[m.causa] || m.causa}{m.motivo && <div className="chico">{m.motivo}</div>}</td>
                  <td>{Number(m.cantidad) > 0 ? '+' : ''}{cantidad(m.cantidad, m.unidad)}</td>
                  <td>{cantidad(m.saldo, m.unidad)}</td>
                  <td>{m.usuario}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {movs && movs.length >= 500 && <p className="chico">Se muestran los 500 más recientes; la planilla trae todos.</p>}
        <a className="enlace" href={urlApi(`${BASE}/${sucursal}/reportes/movimientos.csv${filtro ? `?${filtro}` : ''}`)} download>Descargar para Excel</a>
      </section>
      <section className="panel">
        <h2>Diferencias de conteo del mes</h2>
        <div className="campos">
          <label>Mes<input type="month" value={`${periodo.anio}-${String(periodo.mes).padStart(2, '0')}`}
            onChange={(e) => { const [a, m] = e.target.value.split('-').map(Number); if (a && m) setPeriodo({ anio: a, mes: m }) }} /></label>
        </div>
        {dif && dif.filas.length === 0 && <p className="chico">Sin diferencias en ese mes.</p>}
        {dif && dif.filas.length > 0 && (
          <>
            {'total_clp' in dif && <p>Valor de las diferencias: <strong>{pesos(dif.total_clp)}</strong>{dif.pendientes > 0 && ` · ${dif.pendientes} por revisar`}</p>}
            <table className="tabla">
              <thead><tr><th>Insumo</th><th>Dónde</th><th>Sistema / contado</th><th>Diferencia</th><th>Decisión</th>{'total_clp' in dif && <th>Valor</th>}</tr></thead>
              <tbody>
                {dif.filas.map((f) => (
                  <tr key={f.conteo_id}>
                    <td>{f.nombre}<div className="chico">{f.causa} · {f.contado_por}</div></td>
                    <td>{f.ubicacion}</td>
                    <td>{cantidad(f.sistema, f.unidad)} / {cantidad(f.contado, f.unidad)}</td>
                    <td>{cantidad(f.diferencia, f.unidad)}</td>
                    <td>{f.decision === 'aprobado' ? 'Ajustado' : f.decision === 'rechazado' ? 'No se ajustó' : 'Por revisar'}
                      {f.autorizado_por && <div className="chico">{f.autorizado_por}: {f.motivo_autorizacion}</div>}</td>
                    {'total_clp' in dif && <td>{f.valor_clp === null ? 'sin precio' : pesos(f.valor_clp)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        <a className="enlace" href={urlApi(`${BASE}/${sucursal}/reportes/diferencias/${periodo.anio}/${periodo.mes}.csv`)} download>Descargar para Excel</a>
      </section>
      {administra && <DarDeBaja sucursal={sucursal} datos={datos} hacer={hacer} />}
    </div>
  )
}

function DarDeBaja({ sucursal, datos, hacer }) {
  const [f, setF] = useState({ insumo_id: '', ubicacion_id: '', cantidad: '', tipo: 'vencido', motivo: '' })
  const intento = useRef(crypto.randomUUID())
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const elegido = datos.productos.find((p) => p.insumo_id === f.insumo_id)
  const n = cantidadPositiva(f.cantidad)

  async function registrar() {
    const cuerpo = { ...f, cantidad: n, motivo: f.motivo.trim() }
    const ok = await hacer(`baja:${intento.current}`, `${BASE}/${sucursal}/bajas`, cuerpo, `Baja registrada: salió ${cantidad(n, elegido.unidad)} de ${elegido.nombre}.`)
    if (ok) { intento.current = crypto.randomUUID(); setF((x) => ({ ...x, cantidad: '', motivo: '' })) }
  }

  return (
    <section className="panel">
      <h2>Dar de baja un insumo</h2>
      <p className="chico">Para lo vencido o dañado que se bota. Sale de la ubicación donde estaba y queda como merma, no como venta.</p>
      <div className="campos">
        <ElegirInsumo insumos={datos.productos} valor={f.insumo_id} alCambiar={(v) => setF((x) => ({ ...x, insumo_id: v }))} />
        <label>Dónde estaba
          <select value={f.ubicacion_id} onChange={set('ubicacion_id')}>
            <option value="">Elegir…</option>
            {datos.ubicaciones.map((u) => <option key={u.ubicacion_id} value={u.ubicacion_id}>{u.nombre}</option>)}
          </select>
        </label>
        <label>Por qué
          <select value={f.tipo} onChange={set('tipo')}>
            <option value="vencido">Vencido o bloqueado</option>
            <option value="danado">Dañado</option>
          </select>
        </label>
        <label>Cantidad{elegido ? ` (${cantidad(1, elegido.unidad).replace(/^1 /, '')})` : ''}<input inputMode="decimal" value={f.cantidad} onChange={set('cantidad')} /></label>
        <label>Qué pasó<input maxLength={300} value={f.motivo} onChange={set('motivo')} /></label>
        <button className="peligro" disabled={!elegido || !f.ubicacion_id || n === null || !f.motivo.trim()} onClick={registrar}>Dar de baja</button>
      </div>
    </section>
  )
}
