'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { edicionEncargo, enlaceWhatsapp, factorValido, revisionEncargo, textoCambio, textoPedidoProveedor } from '../../lib/bodega.js'
import { fechaChile, pesos } from '../../lib/formato.js'

const BASE = '/cafeteria/abastecimiento'
const CAMINO = { directo: 'Directo al proveedor', compras: 'Por el encargado de compras' }
const cifra = (v) => Number(v).toLocaleString('es-CL', { maximumFractionDigits: 2 })

function leer(ruta) {
  return api(ruta).then((r) => (r.estado === 200 ? r.datos : [])).catch(() => [])
}

// Compra sugerida: lo que bajó de su mínimo, hasta su nivel ideal, descontando lo ya pedido. El administrador
// del local la valida, cambia o quita (0 = no pedir) y la autoriza: lo directo sale como orden aprobada al
// proveedor (contabilidad la ve) y lo demás como solicitud al encargado de compras.
export function Sugerencia({ sucursal, autoriza, ejecutar, version, alAutorizar }) {
  const [filas, setFilas] = useState(null)
  const [cantidades, setCantidades] = useState({})
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const s = await leer(`${BASE}/${sucursal}/sugerencia`)
    setFilas(s)
    setCantidades(Object.fromEntries(s.map((x) => [x.insumo_id, String(Number(x.sugerido))])))
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar, version])

  const lineas = (filas || []).map((x) => ({ insumo_id: x.insumo_id, cantidad: Number(String(cantidades[x.insumo_id] ?? '').replace(',', '.')) }))
  const validas = lineas.length > 0 && lineas.every((l) => Number.isFinite(l.cantidad) && l.cantidad >= 0) && lineas.some((l) => l.cantidad > 0)

  async function autorizar() {
    const ok = await ejecutar(`sugerencia:${intento.current}`, `${BASE}/${sucursal}/sugerencia/autorizacion`, { lineas },
      (d) => `Autorizado: ${d.ordenes.length} pedido(s) directo(s) al proveedor${d.solicitud_id ? ' y un pedido al encargado de compras' : ''}. Contabilidad ya lo ve.`)
    if (ok) { intento.current = crypto.randomUUID(); if (alAutorizar) alAutorizar() }
    await cargar()
  }

  return (
    <section className="panel bloque">
      <h2>Compra sugerida</h2>
      <p className="chico">Lo que quedó en su mínimo o más abajo, hasta su nivel ideal, descontando lo que ya está pedido. Es una sugerencia: revisa las cantidades antes de autorizar.</p>
      {filas === null && <p className="chico">Calculando…</p>}
      {filas && filas.length === 0 && <p className="chico">Nada bajo su mínimo. Si falta configurar insumos, hazlo en «Mínimos y nivel ideal».</p>}
      {filas && filas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Insumo</th><th>Queda / mínimo / ideal</th><th>Ya pedido</th><th>Camino</th><th>Pedir (unidades de compra)</th></tr></thead>
          <tbody>
            {filas.map((x) => (
              <tr key={x.insumo_id}>
                <td>{x.nombre}</td>
                <td>{cifra(x.disponible)} / {cifra(x.minimo)} / {cifra(x.objetivo)} {x.unidad}</td>
                <td>{Number(x.en_camino) ? cifra(x.en_camino) : '—'}</td>
                <td>{CAMINO[x.canal]}{x.proveedor && <div className="chico">{x.proveedor}</div>}</td>
                <td>
                  {autoriza
                    ? <input aria-label={`Cantidad de ${x.nombre}`} inputMode="decimal" value={cantidades[x.insumo_id] ?? ''} style={{ maxWidth: 90 }}
                        onChange={(e) => setCantidades((c) => ({ ...c, [x.insumo_id]: e.target.value }))} />
                    : cifra(x.sugerido)}
                  {autoriza && String(Number(x.sugerido)) !== String(cantidades[x.insumo_id]) && <div className="chico">sugerido {cifra(x.sugerido)}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {autoriza && filas && filas.length > 0 && (
        <div><button className="primario" disabled={!validas} onClick={autorizar}>Autorizar pedido</button></div>
      )}
    </section>
  )
}

export function ConfigReposicion({ sucursal, insumos, ejecutar, alGuardar }) {
  const [config, setConfig] = useState([])
  const [proveedores, setProveedores] = useState([])
  const [f, setF] = useState({ insumo_id: '', minimo: '', objetivo: '', factor_compra: '1', canal: 'compras', proveedor_id: '', minimo_operativa: '' })

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const [c, p] = await Promise.all([leer(`${BASE}/${sucursal}/reposicion`), leer(`${BASE}/${sucursal}/proveedores`)])
    setConfig(c)
    setProveedores(p)
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const n = (v) => Number(String(v).replace(',', '.'))
  const unidad = (insumos.find((x) => x.insumo_id === f.insumo_id) || {}).unidad || ''
  const valida = f.insumo_id && f.minimo !== '' && n(f.minimo) >= 0 && n(f.objetivo) > 0 && n(f.objetivo) >= n(f.minimo) &&
    factorValido(f.factor_compra) !== null && (f.minimo_operativa === '' || n(f.minimo_operativa) >= 0) && (f.canal === 'compras' || f.proveedor_id)

  function editar(x) {
    setF({ insumo_id: x.insumo_id, minimo: String(Number(x.minimo)), objetivo: String(Number(x.objetivo)),
      factor_compra: String(Number(x.factor_compra)), canal: x.canal, proveedor_id: x.proveedor_id || '',
      minimo_operativa: x.minimo_operativa === null || x.minimo_operativa === undefined ? '' : String(Number(x.minimo_operativa)) })
  }

  async function guardar() {
    const cuerpo = { minimo: n(f.minimo), objetivo: n(f.objetivo), factor_compra: factorValido(f.factor_compra), canal: f.canal,
      proveedor_id: f.canal === 'directo' ? f.proveedor_id : null, minimo_operativa: f.minimo_operativa === '' ? null : n(f.minimo_operativa) }
    const ok = await ejecutar(`reposicion:${f.insumo_id}`, `${BASE}/${sucursal}/reposicion/${f.insumo_id}`, cuerpo, 'Guardado.')
    if (ok) { setF((x) => ({ ...x, insumo_id: '', minimo: '', objetivo: '' })); await cargar(); if (alGuardar) alGuardar() }
  }

  return (
    <section className="panel bloque">
      <h2>Mínimos y nivel ideal</h2>
      <p className="chico">Cantidades en la unidad del insumo. El mínimo y el nivel ideal cuentan bodega y cocina juntas; el mínimo en la cocina avisa cuándo traer de la bodega. «Cada unidad de compra trae» convierte el pedido: por ejemplo, una caja de leche trae 12000 ml.</p>
      <div className="campos">
        <label>Insumo
          <select value={f.insumo_id} onChange={set('insumo_id')}>
            <option value="">Elegir…</option>
            {insumos.map((x) => <option key={x.insumo_id} value={x.insumo_id}>{x.nombre}</option>)}
          </select>
        </label>
        <label>Mínimo {unidad}<input inputMode="decimal" value={f.minimo} onChange={set('minimo')} /></label>
        <label>Nivel ideal {unidad}<input inputMode="decimal" value={f.objetivo} onChange={set('objetivo')} /></label>
        <label>Mínimo en la cocina {unidad} (opcional)<input inputMode="decimal" value={f.minimo_operativa} onChange={set('minimo_operativa')} /></label>
        <label>Cada unidad de compra trae<input inputMode="decimal" value={f.factor_compra} onChange={set('factor_compra')} /></label>
        <label>Camino
          <select value={f.canal} onChange={set('canal')}>
            <option value="compras">Por el encargado de compras</option>
            <option value="directo">Directo al proveedor</option>
          </select>
        </label>
        {f.canal === 'directo' && (
          <label>Proveedor habitual
            <select value={f.proveedor_id} onChange={set('proveedor_id')}>
              <option value="">Elegir…</option>
              {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
            </select>
          </label>
        )}
      </div>
      {f.minimo !== '' && f.objetivo !== '' && n(f.objetivo) < n(f.minimo) && <p className="alerta chico">El nivel ideal no puede ser menor que el mínimo.</p>}
      <div><button className="primario" disabled={!valida} onClick={guardar}>Guardar</button></div>
      {config.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Insumo</th><th>Mínimo / ideal</th><th>Trae</th><th>Camino</th><th /></tr></thead>
          <tbody>
            {config.map((x) => (
              <tr key={x.insumo_id}>
                <td>{x.nombre}</td>
                <td>{cifra(x.minimo)} / {cifra(x.objetivo)} {x.unidad}</td>
                <td>{cifra(x.factor_compra)} {x.unidad}</td>
                <td>{CAMINO[x.canal]}{x.proveedor && <div className="chico">{x.proveedor}</div>}</td>
                <td><button onClick={() => editar(x)}>Cambiar</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

const detalleTexto = (d) => d.map((x) => `${x.insumo}: ${cifra(x.cantidad)}`).join(' · ')
const ESTADO = { autorizada: 'autorizado', aprobada: 'aprobada', borrador: 'borrador', parcial: 'recibida en parte', completa: 'recibida' }

// Contabilidad: pedidos directos al proveedor y pedidos autorizados al encargado de compras, desde la autorización.
export function PedidosContabilidad({ version }) {
  const [filas, setFilas] = useState([])
  useEffect(() => { leer(`${BASE}/pedidos-contabilidad`).then(setFilas) }, [version])
  return (
    <section className="panel bloque">
      <h2>Pedidos informados a contabilidad</h2>
      {filas.length === 0 && <p className="chico">Todavía no hay pedidos.</p>}
      {filas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Fecha</th><th>A quién</th><th>Qué</th><th>Estado</th><th>Monto estimado</th></tr></thead>
          <tbody>
            {filas.map((p) => (
              <tr key={p.id}>
                <td>{fechaChile(p.creado_en)}<div className="chico">{p.sucursal_id} · {p.pedido_por}</div></td>
                <td>{p.tipo === 'pedido_compras' ? 'Encargado de compras' : p.proveedor}
                  <div className="chico">{CAMINO[p.canal]}{p.origen === 'sugerida' ? ' · desde la sugerencia' : ''}</div></td>
                <td>{detalleTexto(p.detalle)}</td>
                <td>{ESTADO[p.estado] || p.estado}</td>
                <td>{p.monto_estimado_clp === null || p.monto_estimado_clp === undefined ? 'sin precio' : pesos(Number(p.monto_estimado_clp))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

// Encargos autorizados que aún no llegan (RF-076, ADR-0021): la cafetería cambia la cantidad y el proveedor de cada línea
// sin otra aprobación. Cada cambio crea una versión nueva, que reemplaza a la anterior y le llega a quien compra.
export function Encargos({ sucursal, puedeCambiar, ejecutar, version }) {
  const [filas, setFilas] = useState(null)
  const [proveedores, setProveedores] = useState([])
  const [editando, setEditando] = useState(null)
  const [edicion, setEdicion] = useState({})
  const [motivo, setMotivo] = useState('')
  const [intentado, setIntentado] = useState(false)
  const intento = useRef(crypto.randomUUID())

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const [e, p] = await Promise.all([leer(`/cafeteria/encargos/${sucursal}`), leer(`${BASE}/${sucursal}/proveedores`)])
    setFilas(e)
    setProveedores(p)
  }, [sucursal])
  useEffect(() => { cargar() }, [cargar, version])

  function abrir(e) {
    setEditando(e)
    setEdicion(edicionEncargo(e))
    setMotivo('')
    setIntentado(false)
    intento.current = crypto.randomUUID()
  }

  const revision = editando ? revisionEncargo(editando, edicion, motivo) : null
  async function guardar() {
    setIntentado(true)
    if (revision.problemas.length) return
    const ok = await ejecutar(`encargo:${editando.id}:${intento.current}`, `/cafeteria/encargos/${editando.tipo}/${editando.id}/revision`,
      revision.cuerpo, (d) => `Cambio guardado: ${d.encargos.filter((x) => x.id).map((x) => `versión ${x.version}`).join(', ')}. Quien compra ya recibió la versión nueva.`)
    if (ok) setEditando(null)
    await cargar()
  }

  return (
    <section className="panel bloque">
      <h2>Pedidos autorizados por llegar</h2>
      <p className="chico">Puedes cambiar la cantidad y el proveedor de cada línea. Queda una versión nueva con el motivo, y el encargado de compras o el proveedor reciben el cambio. Agregar o quitar insumos se hace con un pedido nuevo.</p>
      {filas === null && <p className="chico">Cargando…</p>}
      {filas && filas.length === 0 && <p className="chico">No hay pedidos autorizados por llegar.</p>}
      {filas && filas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Quién compra</th><th>Qué</th><th>Versión</th><th></th></tr></thead>
          <tbody>
            {filas.map((e) => (
              <tr key={e.id}>
                <td>{e.destino}<div className="chico">{e.tipo === 'pedido' ? CAMINO.compras : CAMINO.directo} · {fechaChile(e.creado_en)}</div></td>
                <td>{e.lineas.map((l) => `${l.insumo}: ${cifra(l.cantidad)}`).join(' · ')}
                  {e.revisiones.map((r) => (
                    <div key={r.revision + r.tipo} className="chico">Cambiado por {r.por} el {fechaChile(r.en)}: {r.cambios.map(textoCambio).join('; ')}. Motivo: {r.motivo}</div>
                  ))}</td>
                <td>{e.version}</td>
                <td><div className="fila">
                  {puedeCambiar && <button onClick={() => abrir(e)}>Cambiar</button>}
                  {e.tipo === 'orden' && <PedirAlProveedor encargo={e} local={sucursal} />}
                </div></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {editando && (
        <div className="panel bloque">
          <h3>Cambiar pedido a {editando.destino} (versión {editando.version})</h3>
          <table className="tabla">
            <thead><tr><th>Insumo</th><th>Cantidad (unidades de compra)</th><th>Quién lo compra</th></tr></thead>
            <tbody>
              {editando.lineas.map((l) => (
                <tr key={l.insumo_id}>
                  <td>{l.insumo}</td>
                  <td><input aria-label={`Cantidad de ${l.insumo}`} inputMode="decimal" style={{ maxWidth: 90 }} value={edicion[l.insumo_id].cantidad}
                    onChange={(ev) => setEdicion((x) => ({ ...x, [l.insumo_id]: { ...x[l.insumo_id], cantidad: ev.target.value } }))} />
                    <div className="chico">antes {cifra(l.cantidad)}</div></td>
                  <td><select aria-label={`Quién compra ${l.insumo}`} value={edicion[l.insumo_id].destino}
                    onChange={(ev) => setEdicion((x) => ({ ...x, [l.insumo_id]: { ...x[l.insumo_id], destino: ev.target.value } }))}>
                    <option value="">Encargado de compras</option>
                    {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
                  </select></td>
                </tr>
              ))}
            </tbody>
          </table>
          <label>Motivo del cambio<input maxLength={300} value={motivo} onChange={(ev) => setMotivo(ev.target.value)} /></label>
          {intentado && revision.problemas.length > 0 && <ul className="chico alerta">{revision.problemas.map((p) => <li key={p}>{p}</li>)}</ul>}
          <div className="fila"><button className="primario" onClick={guardar}>Guardar cambio</button><button onClick={() => setEditando(null)}>Cancelar</button></div>
        </div>
      )}
    </section>
  )
}

// Encargado de compras: recibe los pedidos ya autorizados por los locales para comprarlos. Solo lectura.
/** ADR-0022: abre la página del proveedor (con la lista para copiar) o WhatsApp con el mensaje escrito. No envía nada. */
function PedirAlProveedor({ encargo, local }) {
  const [copiado, setCopiado] = useState(null) // null, 'ok' o 'manual' (el navegador no dejó copiar)
  const por = encargo.pedido_por
  if (!por) return <span className="chico">Falta indicar cómo se le pide (Compras y facturas → Proveedores)</span>
  const texto = textoPedidoProveedor(encargo, local)
  if (por.canal === 'whatsapp') {
    return <a className="boton" href={enlaceWhatsapp(por.whatsapp, texto)} target="_blank" rel="noopener noreferrer">Pedir por WhatsApp</a>
  }
  return (
    <>
      <button onClick={async () => {
        try { await navigator.clipboard.writeText(texto); setCopiado('ok') } catch { setCopiado('manual') }
      }}>{copiado === 'ok' ? 'Lista copiada' : 'Copiar lista'}</button>
      <a className="boton" href={por.sitio} target="_blank" rel="noopener noreferrer">Abrir página del proveedor</a>
      {copiado === 'manual' && (
        <label className="chico" style={{ width: '100%' }}>El navegador no dejó copiar: selecciona la lista y cópiala desde aquí
          <textarea readOnly rows={encargo.lineas.length + 2} value={texto} onFocus={(ev) => ev.target.select()} />
        </label>
      )}
    </>
  )
}

export function PedidosRecibidos() {
  const [filas, setFilas] = useState(null)
  useEffect(() => { leer(`${BASE}/pedidos-compras`).then(setFilas) }, [])
  return (
    <section className="panel bloque">
      <h2>Pedidos recibidos</h2>
      <p className="chico">Pedidos ya autorizados por el administrador de cada local. Contabilidad los recibe al mismo tiempo.</p>
      {filas === null && <p className="chico">Cargando…</p>}
      {filas && filas.length === 0 && <p className="chico">No hay pedidos.</p>}
      {filas && filas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Fecha</th><th>Local</th><th>Qué comprar</th><th>Autorizó</th></tr></thead>
          <tbody>
            {filas.map((p) => (
              <tr key={p.pedido_id}>
                <td>{fechaChile(p.creado_en)}{p.version > 1 && <div className="chico alerta">Cambiado (versión {p.version})</div>}</td>
                <td>{p.sucursal_id}</td>
                <td>{detalleTexto(p.detalle)}
                  {p.revision && <div className="chico">Cambio: {p.revision.cambios.map(textoCambio).join('; ')}. Motivo: {p.revision.motivo}</div>}</td>
                <td>{p.autorizado_por}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
