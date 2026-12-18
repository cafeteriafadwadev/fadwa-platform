'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { lineasCompraValidas, problemaPedidoProveedor } from '../../lib/bodega.js'
import { Reclamos } from './reclamos.js'
import { PedidosContabilidad } from './reposicion.js'

const BASE = '/cafeteria/abastecimiento'
const num = (v) => Number(String(v).replace(',', '.'))
const lineaNueva = () => ({ insumo_id: '', cantidad: '', precio_unitario_clp: '' })

function cuerpoLineas(lineas) {
  return lineas.map((l) => ({
    insumo_id: l.insumo_id,
    cantidad: num(l.cantidad),
    ...(l.precio_unitario_clp === '' ? {} : { precio_unitario_clp: num(l.precio_unitario_clp) }),
  }))
}

function Lineas({ lineas, setLineas, insumos, etiquetaPrecio }) {
  const cambiar = (i, k, v) => setLineas((ls) => ls.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  return (
    <>
      {lineas.map((l, i) => (
        <div key={i} className="campos">
          <label>Insumo
            <select value={l.insumo_id} onChange={(e) => cambiar(i, 'insumo_id', e.target.value)}>
              <option value="">Elegir…</option>
              {insumos.map((x) => <option key={x.insumo_id} value={x.insumo_id}>{x.nombre}</option>)}
            </select>
          </label>
          <label>Cantidad (paquetes)<input inputMode="decimal" value={l.cantidad} onChange={(e) => cambiar(i, 'cantidad', e.target.value)} /></label>
          <label>{etiquetaPrecio}<input inputMode="decimal" value={l.precio_unitario_clp} onChange={(e) => cambiar(i, 'precio_unitario_clp', e.target.value)} /></label>
          {lineas.length > 1 && <button className="peligro" onClick={() => setLineas((ls) => ls.filter((_, j) => j !== i))}>Quitar</button>}
        </div>
      ))}
      <div><button onClick={() => setLineas((ls) => [...ls, lineaNueva()])}>Agregar línea</button></div>
    </>
  )
}

// Compras (administración, gerencia y finanzas): proveedores, órdenes de compra y facturas.
// Una factura nunca suma inventario: se compara con lo recibido y deja las diferencias para aprobar.
export function Compras({ sucursal, insumos, roles, ejecutar }) {
  const [proveedores, setProveedores] = useState([])
  const [ordenes, setOrdenes] = useState([])
  const [version, setVersion] = useState(0)
  const crea = roles.includes('administracion')
  const factura = roles.includes('administracion') || roles.includes('finanzas')

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const leer = (ruta) => api(ruta).then((r) => (r.estado === 200 ? r.datos : [])).catch(() => [])
    const [p, o] = await Promise.all([leer(`${BASE}/${sucursal}/proveedores`), leer(`${BASE}/${sucursal}/ordenes`)])
    setProveedores(p)
    setOrdenes(o)
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  async function hacer(intencion, ruta, cuerpo, exito) {
    const ok = await ejecutar(intencion, ruta, cuerpo, exito)
    await cargar()
    setVersion((v) => v + 1)
    return ok
  }

  return (
    <div className="bloque">
      {crea && <NuevoProveedor hacer={hacer} />}
      {crea && <ComoSePide proveedores={proveedores} hacer={hacer} />}
      {crea && <NuevaOrden sucursal={sucursal} proveedores={proveedores} insumos={insumos} hacer={hacer} />}
      <OrdenesAbiertas ordenes={ordenes} insumos={insumos} crea={crea} hacer={hacer} />
      {factura && <NuevaFactura proveedores={proveedores} ordenes={ordenes} insumos={insumos} hacer={hacer} />}
      {factura && <FacturaXml hacer={hacer} />}
      <PedidosContabilidad version={version} />
      <Reclamos roles={roles} ejecutar={ejecutar} version={version} />
    </div>
  )
}

function NuevoProveedor({ hacer }) {
  const [rut, setRut] = useState('')
  const [razon, setRazon] = useState('')
  return (
    <section className="panel bloque">
      <h2>Proveedores</h2>
      <div className="campos">
        <label>RUT<input value={rut} onChange={(e) => setRut(e.target.value)} placeholder="76.543.210-3" /></label>
        <label>Razón social<input value={razon} onChange={(e) => setRazon(e.target.value)} /></label>
        <button className="primario" disabled={!rut.trim() || !razon.trim()}
          onClick={async () => {
            if (await hacer(`proveedor:${rut}`, `${BASE}/proveedores`, { rut, razon_social: razon }, 'Proveedor guardado.')) { setRut(''); setRazon('') }
          }}>Guardar proveedor</button>
      </div>
    </section>
  )
}

const CANALES = { '': 'Sin indicar', web: 'Página web del proveedor', whatsapp: 'WhatsApp' }

/** ADR-0022: cómo se le hace el pedido a cada proveedor directo. Las claves de esos perfiles no se guardan aquí. */
function ComoSePide({ proveedores, hacer }) {
  const [editando, setEditando] = useState(null)
  const [canal, setCanal] = useState('')
  const [sitio, setSitio] = useState('')
  const [whatsapp, setWhatsapp] = useState('')
  const problema = editando ? problemaPedidoProveedor({ canal, sitio, whatsapp }) : null
  function abrir(p) {
    setEditando(p); setCanal(p.canal_pedido || ''); setSitio(p.sitio_pedido || ''); setWhatsapp(p.whatsapp_pedido ? `+${p.whatsapp_pedido}` : '')
  }
  if (!proveedores.length) return null
  return (
    <section className="panel bloque">
      <h2>Cómo se le pide a cada proveedor</h2>
      <p className="chico">Para lo que no compra el encargado de compras. Con la página web, el pedido trae un botón para abrirla y otro para copiar la lista; con WhatsApp, se abre el chat con el mensaje escrito y tú lo envías. No escribas aquí claves de las páginas.</p>
      <table className="tabla">
        <thead><tr><th>Proveedor</th><th>Cómo se le pide</th><th></th></tr></thead>
        <tbody>
          {proveedores.map((p) => (
            <tr key={p.proveedor_id}>
              <td>{p.razon_social}</td>
              <td>{CANALES[p.canal_pedido || '']}<div className="chico">{p.canal_pedido === 'web' ? p.sitio_pedido : p.canal_pedido === 'whatsapp' ? `+${p.whatsapp_pedido}` : ''}</div></td>
              <td><button onClick={() => abrir(p)}>Cambiar</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      {editando && (
        <div className="campos">
          <label>Cómo se le pide a {editando.razon_social}
            <select value={canal} onChange={(e) => setCanal(e.target.value)}>
              {Object.entries(CANALES).map(([v, t]) => <option key={v} value={v}>{t}</option>)}
            </select>
          </label>
          {canal === 'web' && <label>Página para hacer el pedido<input value={sitio} onChange={(e) => setSitio(e.target.value)} placeholder="https://…" /></label>}
          {canal === 'whatsapp' && <label>Número de WhatsApp<input value={whatsapp} inputMode="tel" onChange={(e) => setWhatsapp(e.target.value)} placeholder="+56 9 1234 5678" /></label>}
          {problema && <p className="chico">{problema}</p>}
          <div className="fila">
            <button className="primario" disabled={!!problema}
              onClick={async () => {
                const cuerpo = { canal: canal || null, sitio: canal === 'web' ? sitio : null, whatsapp: canal === 'whatsapp' ? whatsapp : null }
                if (await hacer(`pedido-proveedor:${editando.proveedor_id}:${canal}:${sitio}:${whatsapp}`, `${BASE}/proveedores/${editando.proveedor_id}/pedido`,
                  cuerpo, 'Guardado cómo se le pide a este proveedor.')) setEditando(null)
              }}>Guardar</button>
            <button onClick={() => setEditando(null)}>Cancelar</button>
          </div>
        </div>
      )}
    </section>
  )
}

function NuevaOrden({ sucursal, proveedores, insumos, hacer }) {
  const [proveedor, setProveedor] = useState('')
  const [lineas, setLineas] = useState([lineaNueva()])
  const intento = useRef(crypto.randomUUID())
  const valida = proveedor && lineasCompraValidas(lineas)
  return (
    <section className="panel bloque">
      <h2>Nueva orden de compra</h2>
      <p className="chico">La orden queda en borrador hasta que administración o gerencia la apruebe en «Por aprobar». Solo una orden aprobada se puede recibir.</p>
      <label style={{ maxWidth: 320 }}>Proveedor
        <select value={proveedor} onChange={(e) => setProveedor(e.target.value)}>
          <option value="">Elegir…</option>
          {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
        </select>
      </label>
      <Lineas lineas={lineas} setLineas={setLineas} insumos={insumos} etiquetaPrecio="Precio pactado por paquete $" />
      <div>
        <button className="primario" disabled={!valida}
          onClick={async () => {
            if (await hacer(`orden:${intento.current}`, `${BASE}/${sucursal}/ordenes`, { proveedor_id: proveedor, lineas: cuerpoLineas(lineas) },
              'Orden creada en borrador. Falta su aprobación.')) {
              intento.current = crypto.randomUUID(); setLineas([lineaNueva()]); setProveedor('')
            }
          }}>Crear orden</button>
      </div>
    </section>
  )
}

function OrdenesAbiertas({ ordenes, insumos, crea, hacer }) {
  const [cancelando, setCancelando] = useState('')
  const [motivo, setMotivo] = useState('')
  const nombre = (id) => (insumos.find((x) => x.insumo_id === id) || {}).nombre || id
  return (
    <section className="panel bloque">
      <h2>Órdenes abiertas</h2>
      {ordenes.length === 0 && <p className="chico">No hay órdenes abiertas.</p>}
      {ordenes.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Proveedor</th><th>Estado</th><th>Pedido / recibido / pendiente</th><th /></tr></thead>
          <tbody>
            {ordenes.map((o) => (
              <tr key={o.orden_id}>
                <td>{o.proveedor}<div className="chico">{String(o.creada_en).slice(0, 10)}</div></td>
                <td>{o.estado}</td>
                <td>{o.lineas.map((l) => <div key={l.linea}>{nombre(l.insumo_id)}: {Number(l.pedido)} / {Number(l.recibido)} / <strong>{Number(l.pendiente)}</strong></div>)}</td>
                <td>
                  {crea && cancelando !== o.orden_id && <button className="peligro" onClick={() => { setCancelando(o.orden_id); setMotivo('') }}>Cancelar</button>}
                  {cancelando === o.orden_id && (
                    <div className="fila">
                      <input placeholder="Motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} style={{ maxWidth: 200 }} />
                      <button className="peligro" disabled={!motivo.trim()}
                        onClick={async () => { await hacer(`cancelar-orden:${o.orden_id}`, `${BASE}/ordenes/${o.orden_id}/cancelacion`, { motivo: motivo.trim() }, 'Orden cancelada.'); setCancelando('') }}>
                        Confirmar
                      </button>
                      <button onClick={() => setCancelando('')}>Volver</button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

function NuevaFactura({ proveedores, ordenes, insumos, hacer }) {
  const [f, setF] = useState({ proveedor_id: '', tipo_dte: '33', folio: '', fecha_emision: '', fecha_vencimiento: '', orden_id: '', monto_total_clp: '' })
  const [lineas, setLineas] = useState([lineaNueva()])
  const intento = useRef(crypto.randomUUID())
  const valida = f.proveedor_id && f.folio.trim() && lineasCompraValidas(lineas, { precioObligatorio: true })
  const del = ordenes.filter((o) => o.proveedor_id === f.proveedor_id)
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  return (
    <section className="panel bloque">
      <h2>Registrar factura de proveedor</h2>
      <p className="chico">La factura no suma inventario: solo se compara con lo recibido y con la orden. Las diferencias (faltante, excedente, precio distinto) quedan en «Por aprobar».</p>
      <div className="campos">
        <label>Proveedor
          <select value={f.proveedor_id} onChange={(e) => setF((x) => ({ ...x, proveedor_id: e.target.value, orden_id: '' }))}>
            <option value="">Elegir…</option>
            {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
          </select>
        </label>
        <label>Tipo de documento
          <select value={f.tipo_dte} onChange={set('tipo_dte')}>
            <option value="33">Factura electrónica (33)</option>
            <option value="34">Factura exenta (34)</option>
          </select>
        </label>
        <label>Folio<input value={f.folio} onChange={set('folio')} /></label>
        <label>Fecha de emisión<input type="date" value={f.fecha_emision} onChange={set('fecha_emision')} /></label>
        <label>Vence el (opcional)<input type="date" value={f.fecha_vencimiento} onChange={set('fecha_vencimiento')} /></label>
        <label>Orden de compra (opcional)
          <select value={f.orden_id} onChange={set('orden_id')}>
            <option value="">Sin orden</option>
            {del.map((o) => <option key={o.orden_id} value={o.orden_id}>{String(o.creada_en).slice(0, 10)} · {o.estado}</option>)}
          </select>
        </label>
        <label>Total $ (opcional)<input inputMode="decimal" value={f.monto_total_clp} onChange={set('monto_total_clp')} /></label>
      </div>
      <Lineas lineas={lineas} setLineas={setLineas} insumos={insumos} etiquetaPrecio="Precio facturado por paquete $" />
      <div>
        <button className="primario" disabled={!valida}
          onClick={async () => {
            const cuerpo = { ...f, tipo_dte: Number(f.tipo_dte), folio: f.folio.trim(), orden_id: f.orden_id || null,
              fecha_emision: f.fecha_emision || null, fecha_vencimiento: f.fecha_vencimiento || null, monto_total_clp: f.monto_total_clp === '' ? null : num(f.monto_total_clp),
              lineas: cuerpoLineas(lineas) }
            const ok = await hacer(`factura:${intento.current}`, `${BASE}/facturas`, cuerpo, (d) => (d.repetida
              ? 'Esa factura ya estaba registrada; no se duplicó.'
              : d.diferencias.length ? { tipo: 'error', texto: `Factura registrada con ${d.diferencias.length} diferencia(s) para revisar en «Por aprobar».` }
                : 'Factura registrada sin diferencias.'))
            if (ok) { intento.current = crypto.randomUUID(); setLineas([lineaNueva()]); setF((x) => ({ ...x, folio: '', fecha_vencimiento: '', monto_total_clp: '' })) }
          }}>Registrar factura</button>
      </div>
    </section>
  )
}

function FacturaXml({ hacer }) {
  const [archivo, setArchivo] = useState(null)
  const [ocupado, setOcupado] = useState(false)
  async function enviar() {
    setOcupado(true)
    const bytes = new Uint8Array(await archivo.arrayBuffer())
    let binario = ''
    for (let i = 0; i < bytes.length; i += 0x8000) binario += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
    await hacer(`factura-xml:${archivo.name}:${archivo.size}`, `${BASE}/facturas/xml`, { contenido_base64: btoa(binario), equivalencias: {} },
      (d) => {
        const notas = d.filter((x) => x.nota_credito_id).length
        return `Archivo leído: ${d.length - notas} factura(s) y ${notas} nota(s) de crédito. ${d.filter((x) => x.repetida).length} ya estaban registradas. Los ítems sin insumo asociado quedan como diferencia para revisar.`
      })
    setOcupado(false)
  }
  return (
    <section className="panel bloque">
      <h2>Cargar factura o nota de crédito desde XML del SII</h2>
      <p className="chico">Una nota de crédito (tipo 61) rebaja la factura que menciona y cierra su reclamo abierto.</p>
      <div className="fila">
        <input type="file" accept=".xml,text/xml,application/xml" onChange={(e) => setArchivo(e.target.files[0] || null)} style={{ maxWidth: 360 }} />
        <button className="primario" disabled={!archivo || ocupado || archivo.size > 1_500_000} onClick={enviar}>Cargar</button>
      </div>
      {archivo && archivo.size > 1_500_000 && <p className="alerta">El archivo supera 1,5 MB.</p>}
    </section>
  )
}
