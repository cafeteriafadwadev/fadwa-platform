'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { contenidoInsumo, precioVisible, problemaPrecio } from '../../lib/bodega.js'
import { pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/precios'
const hoyChile = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Santiago' })
const fecha = (iso) => (iso ? iso.split('-').reverse().join('-') : '—')
const ESCALA = { ml: 'L', g: 'kg' }
const verPrecio = (neto, unidad) => {
  const p = precioVisible(neto, unidad)
  return p ? `${pesos(p.valor)} / ${p.unidad}` : '—'
}

// Precio pagado contra precio de mercado (RF-075, D-06, ADR-0017). Compara el último costo recibido con la referencia
// más baja de los comercios de la localidad del local (Chillán), todo sin IVA y por litro, kilo o unidad.
// Las cotizaciones de proveedores se guardan aparte. Nada de esto cambia costos ni precios de venta.
export function Precios({ sucursal, roles, ejecutar }) {
  const anota = ['administracion', 'gerencia', 'compras'].some((r) => roles.includes(r))
  const cotiza = ['administracion', 'compras'].some((r) => roles.includes(r))
  const [filas, setFilas] = useState(null)
  const [proveedores, setProveedores] = useState([])
  const [abierto, setAbierto] = useState('')
  const [detalle, setDetalle] = useState(null)
  const [soloComparables, setSoloComparables] = useState(true)
  const [error, setError] = useState('')

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const [r, p] = await Promise.all([api(`${BASE}/${sucursal}`), api(`/cafeteria/abastecimiento/${sucursal}/proveedores`)])
      if (r.estado === 200) { setFilas(r.datos); setError('') } else setError(mensajeError(r.estado, r.datos))
      if (p.estado === 200) setProveedores(p.datos)
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [sucursal])
  useEffect(() => { cargar() }, [cargar])

  const verDetalle = useCallback(async (insumo) => {
    if (!insumo) { setDetalle(null); return }
    const r = await api(`${BASE}/${sucursal}/insumos/${encodeURIComponent(insumo)}`)
    setDetalle(r.estado === 200 ? r.datos : null)
  }, [sucursal])
  useEffect(() => { verDetalle(abierto) }, [abierto, verDetalle])

  async function hacer(...args) {
    const ok = await ejecutar(...args)
    if (ok) { await cargar(); await verDetalle(abierto) }
    return ok
  }

  if (error) return <div className="aviso error" role="alert">{error}</div>
  if (!filas) return <p className="chico">Cargando…</p>
  const conDatos = filas.filter((f) => f.pagado || f.mercado)
  const vista = soloComparables ? conDatos : filas
  const localidad = conDatos[0]?.localidad || 'Chillán'
  return (
    <div className="bloque">
      <section className="panel">
        <h2>Lo que pagamos contra el mercado de {localidad}</h2>
        <p className="chico">El último precio recibido junto al más barato de los comercios de {localidad}, los dos sin IVA. Es solo una referencia: no cambia costos ni precios de venta.</p>
        <p className="chico">Cada vez que se va a comprar, anota los precios del comercio: lo consultado antes del lunes de esta semana aparece como «Actualizar antes de comprar».</p>
        <label className="fila chico"><input type="checkbox" style={{ width: 'auto' }} checked={soloComparables} onChange={(e) => setSoloComparables(e.target.checked)} /> Solo insumos con precios</label>
        {vista.length === 0 && <p className="chico">Todavía no hay precios anotados.</p>}
        {vista.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Insumo</th><th>Último pagado</th><th>Más barato en {localidad}</th><th>Diferencia</th><th></th></tr></thead>
            <tbody>
              {vista.map((f) => {
                const caro = f.diferencia_pct !== null && Number(f.diferencia_pct) > 0
                return (
                  <tr key={f.insumo_id}>
                    <td>{f.nombre}</td>
                    <td>{f.pagado ? <>{verPrecio(f.pagado.neto_por_unidad, f.unidad)}<div className="chico">{f.pagado.proveedor || '—'} · {fecha(f.pagado.fecha)}</div></> : 'sin compras'}</td>
                    <td>{f.mercado ? <>{verPrecio(f.mercado.neto_por_unidad, f.unidad)}<div className="chico">{f.mercado.comercio} · {f.mercado.producto}{f.mercado.tipo_precio === 'oferta' ? ' (oferta)' : ''} · consultado el {fecha(f.mercado.fecha_consulta)}</div>
                      {f.mercado.por_actualizar && <div className="chico alerta">Actualizar antes de comprar (última consulta {fecha(f.mercado.ultima_consulta)})</div>}</> : 'sin referencia'}</td>
                    <td className={caro ? 'alerta' : ''}>{f.diferencia_pct === null ? '—'
                      : `${caro ? 'Pagamos ' : 'Ahorramos '}${verPrecio(Math.abs(Number(f.diferencia_por_unidad)), f.unidad)} (${Math.abs(Number(f.diferencia_pct)).toLocaleString('es-CL')}%)`}</td>
                    <td><button onClick={() => setAbierto(abierto === f.insumo_id ? '' : f.insumo_id)}>{abierto === f.insumo_id ? 'Cerrar' : 'Historial'}</button></td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
        <a className="enlace" href={urlApi(`${BASE}/${sucursal}/comparacion.csv`)} download>Descargar para Excel</a>
      </section>
      {abierto && detalle && <Historial fila={filas.find((f) => f.insumo_id === abierto)} detalle={detalle} />}
      {anota && <NuevaReferencia sucursal={sucursal} insumos={filas} hacer={hacer} />}
      {cotiza && <NuevaCotizacion sucursal={sucursal} insumos={filas} proveedores={proveedores} hacer={hacer} />}
    </div>
  )
}

function Historial({ fila, detalle }) {
  return (
    <section className="panel">
      <h2>Historial de {fila.nombre}</h2>
      <h3>Precios vistos en comercios</h3>
      {detalle.referencias.length === 0 ? <p className="chico">Sin referencias.</p> : (
        <table className="tabla">
          <thead><tr><th>Consulta</th><th>Comercio</th><th>Producto</th><th>Precio</th><th>Sin IVA</th></tr></thead>
          <tbody>
            {detalle.referencias.map((r) => (
              <tr key={r.referencia_id}><td>{fecha(r.fecha_consulta)}</td><td>{r.comercio}</td><td>{r.producto}{r.tipo_precio === 'oferta' ? ' (oferta)' : ''}</td>
                <td>{pesos(r.precio_clp)}</td><td>{verPrecio(r.neto_por_unidad, fila.unidad)}</td></tr>
            ))}
          </tbody>
        </table>
      )}
      <h3>Cotizaciones de proveedores</h3>
      {detalle.cotizaciones.length === 0 ? <p className="chico">Sin cotizaciones.</p> : (
        <table className="tabla">
          <thead><tr><th>Fecha</th><th>Proveedor</th><th>Precio</th><th>Sin IVA</th><th>Contra la anterior</th></tr></thead>
          <tbody>
            {detalle.cotizaciones.map((x) => (
              <tr key={x.cotizacion_id}><td>{fecha(x.fecha)}{x.vigente_hasta ? <div className="chico">hasta el {fecha(x.vigente_hasta)}</div> : null}</td>
                <td>{x.proveedor}{x.nota ? <div className="chico">{x.nota}</div> : null}</td><td>{pesos(x.precio_clp)}</td>
                <td>{verPrecio(x.neto_por_unidad, fila.unidad)}</td>
                <td>{x.variacion_pct === null ? '—' : `${Number(x.variacion_pct) > 0 ? 'Subió' : 'Bajó'} ${Math.abs(Number(x.variacion_pct)).toLocaleString('es-CL')}%`}</td></tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

function SelectorInsumo({ insumos, valor, cambiar }) {
  return (
    <label>Insumo
      <select value={valor} onChange={(e) => cambiar(e.target.value)}>
        <option value="">Elige…</option>
        {insumos.map((i) => <option key={i.insumo_id} value={i.insumo_id}>{i.nombre}</option>)}
      </select>
    </label>
  )
}

function NuevaReferencia({ sucursal, insumos, hacer }) {
  const vacio = { insumo: '', comercio: '', producto: '', precio: '', contenido: '1', tipo: 'vigente', fecha: hoyChile(), fuente: '' }
  const [f, setF] = useState(vacio)
  const unidad = insumos.find((i) => i.insumo_id === f.insumo)?.unidad
  const problema = problemaPrecio({ ...f, hoy: hoyChile() })
  async function guardar(e) {
    e.preventDefault()
    if (problema) return
    const ok = await hacer(`precio:${sucursal}:${f.insumo}:${f.comercio}:${f.producto}:${f.precio}:${f.fecha}`, `${BASE}/${sucursal}/referencias`,
      { insumo_id: f.insumo, comercio: f.comercio.trim(), producto: f.producto.trim(), precio_clp: Number(String(f.precio).replace(',', '.')),
        contenido: contenidoInsumo(f.contenido, unidad), tipo_precio: f.tipo, fecha_consulta: f.fecha, incluye_iva: true,
        fuente: f.fuente.trim() || null }, 'Precio de mercado anotado.')
    if (ok) setF({ ...vacio, comercio: f.comercio, fecha: f.fecha })
  }
  return (
    <form className="panel" onSubmit={guardar}>
      <h2>Anotar un precio de comercio</h2>
      <p className="chico">El precio tal como sale en la góndola o en la página del comercio, con IVA. El sistema lo pasa a sin IVA.</p>
      <div className="fila">
        <SelectorInsumo insumos={insumos} valor={f.insumo} cambiar={(v) => setF({ ...f, insumo: v })} />
        <label>Comercio<input value={f.comercio} list="comercios" onChange={(e) => setF({ ...f, comercio: e.target.value })} /></label>
        <datalist id="comercios">{['Unimarc', 'Supermercados Eltit', 'Santa Isabel', 'Alvi'].map((c) => <option key={c} value={c} />)}</datalist>
        <label>Producto<input value={f.producto} placeholder="Marca y formato" onChange={(e) => setF({ ...f, producto: e.target.value })} /></label>
        <label>Precio<input inputMode="decimal" value={f.precio} onChange={(e) => setF({ ...f, precio: e.target.value })} /></label>
        <label>Trae ({ESCALA[unidad] || unidad || '—'})<input inputMode="decimal" value={f.contenido} onChange={(e) => setF({ ...f, contenido: e.target.value })} /></label>
        <label>Tipo
          <select value={f.tipo} onChange={(e) => setF({ ...f, tipo: e.target.value })}>
            <option value="vigente">Precio normal</option><option value="oferta">Oferta</option><option value="regular">Precio mayorista</option>
          </select>
        </label>
        <label>Consultado el<input type="date" value={f.fecha} max={hoyChile()} onChange={(e) => setF({ ...f, fecha: e.target.value })} /></label>
        <label>Dónde se vio (opcional)<input value={f.fuente} onChange={(e) => setF({ ...f, fuente: e.target.value })} /></label>
      </div>
      {f.insumo && problema && <p className="chico">{problema}</p>}
      <button className="primario" disabled={!!problema}>Anotar precio</button>
    </form>
  )
}

function NuevaCotizacion({ sucursal, insumos, proveedores, hacer }) {
  const vacio = { insumo: '', proveedor: '', precio: '', contenido: '1', iva: false, fecha: hoyChile(), hasta: '', nota: '' }
  const [f, setF] = useState(vacio)
  const unidad = insumos.find((i) => i.insumo_id === f.insumo)?.unidad
  const problema = !f.proveedor && f.insumo ? 'Elige el proveedor.' : problemaPrecio({ ...f, hoy: undefined })
  async function guardar(e) {
    e.preventDefault()
    if (problema) return
    const ok = await hacer(`cotizacion:${sucursal}:${f.proveedor}:${f.insumo}:${f.precio}:${f.fecha}`, `${BASE}/${sucursal}/cotizaciones`,
      { proveedor_id: f.proveedor, insumo_id: f.insumo, precio_clp: Number(String(f.precio).replace(',', '.')),
        contenido: contenidoInsumo(f.contenido, unidad), incluye_iva: f.iva, fecha: f.fecha, vigente_hasta: f.hasta || null,
        nota: f.nota.trim() || null }, 'Cotización guardada.')
    if (ok) setF({ ...vacio, proveedor: f.proveedor })
  }
  return (
    <form className="panel" onSubmit={guardar}>
      <h2>Anotar una cotización de proveedor</h2>
      <p className="chico">Lo que un proveedor ofrece cobrar. Queda aparte de lo que de verdad se pagó.</p>
      <div className="fila">
        <label>Proveedor
          <select value={f.proveedor} onChange={(e) => setF({ ...f, proveedor: e.target.value })}>
            <option value="">Elige…</option>
            {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
          </select>
        </label>
        <SelectorInsumo insumos={insumos} valor={f.insumo} cambiar={(v) => setF({ ...f, insumo: v })} />
        <label>Precio<input inputMode="decimal" value={f.precio} onChange={(e) => setF({ ...f, precio: e.target.value })} /></label>
        <label>Trae ({ESCALA[unidad] || unidad || '—'})<input inputMode="decimal" value={f.contenido} onChange={(e) => setF({ ...f, contenido: e.target.value })} /></label>
        <label className="fila chico"><input type="checkbox" style={{ width: 'auto' }} checked={f.iva} onChange={(e) => setF({ ...f, iva: e.target.checked })} /> El precio incluye IVA</label>
        <label>Fecha<input type="date" value={f.fecha} onChange={(e) => setF({ ...f, fecha: e.target.value })} /></label>
        <label>Vale hasta (opcional)<input type="date" value={f.hasta} onChange={(e) => setF({ ...f, hasta: e.target.value })} /></label>
        <label>Nota (opcional)<input value={f.nota} onChange={(e) => setF({ ...f, nota: e.target.value })} /></label>
      </div>
      {f.insumo && problema && <p className="chico">{problema}</p>}
      <button className="primario" disabled={!!problema}>Guardar cotización</button>
    </form>
  )
}
