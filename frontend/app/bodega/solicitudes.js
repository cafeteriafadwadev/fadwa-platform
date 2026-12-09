'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { lineasSolicitudValidas } from '../../lib/bodega.js'
import { fechaChile } from '../../lib/formato.js'

const BASE = '/cafeteria/abastecimiento'
const num = (v) => Number(String(v).replace(',', '.'))
const lineaNueva = () => ({ insumo_id: '', cantidad: '' })
const ESTADO = { pendiente: 'Pendiente', convertida: 'Pedida al proveedor', rechazada: 'Rechazada' }

function nombre(insumos, id) {
  return (insumos.find((x) => x.insumo_id === id) || {}).nombre || id
}

function leer(ruta) {
  return api(ruta).then((r) => (r.estado === 200 ? r.datos : [])).catch(() => [])
}

// Solicitud de compra (RF-031): bodega o cocina piden lo que falta; Administración la convierte en
// orden de compra o la rechaza con motivo en «Por aprobar».
export function Pedir({ sucursal, insumos, ejecutar }) {
  const [lineas, setLineas] = useState([lineaNueva()])
  const [motivo, setMotivo] = useState('')
  const [historial, setHistorial] = useState([])
  const intento = useRef(crypto.randomUUID())
  const cambiar = (i, k, v) => setLineas((ls) => ls.map((l, j) => (j === i ? { ...l, [k]: v } : l)))
  const valida = lineasSolicitudValidas(lineas)

  const cargar = useCallback(async () => {
    if (sucursal) setHistorial(await leer(`${BASE}/${sucursal}/solicitudes?todas=true`))
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  async function enviar() {
    const cuerpo = { lineas: lineas.map((l) => ({ insumo_id: l.insumo_id, cantidad: num(l.cantidad) })), motivo: motivo.trim() }
    const ok = await ejecutar(`solicitud:${intento.current}`, `${BASE}/${sucursal}/solicitudes`, cuerpo,
      'Solicitud enviada: Administración la verá en «Por aprobar».')
    if (ok) { intento.current = crypto.randomUUID(); setLineas([lineaNueva()]); setMotivo('') }
    await cargar()
  }

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Pedir compra</h2>
        <p className="chico">Anota lo que falta. Administración elige el proveedor y lo convierte en orden de compra, o la rechaza explicando por qué.</p>
        {lineas.map((l, i) => (
          <div key={i} className="campos">
            <label>Insumo
              <select value={l.insumo_id} onChange={(e) => cambiar(i, 'insumo_id', e.target.value)}>
                <option value="">Elegir…</option>
                {insumos.map((x) => <option key={x.insumo_id} value={x.insumo_id}>{x.nombre}</option>)}
              </select>
            </label>
            <label>Cantidad (paquetes)<input inputMode="decimal" value={l.cantidad} onChange={(e) => cambiar(i, 'cantidad', e.target.value)} /></label>
            {lineas.length > 1 && <button className="peligro" onClick={() => setLineas((ls) => ls.filter((_, j) => j !== i))}>Quitar</button>}
          </div>
        ))}
        <div><button onClick={() => setLineas((ls) => [...ls, lineaNueva()])}>Agregar línea</button></div>
        <label>Para qué o por qué (opcional)<input value={motivo} onChange={(e) => setMotivo(e.target.value)} /></label>
        {!valida && lineas.some((l) => l.insumo_id) && new Set(lineas.map((l) => l.insumo_id)).size !== lineas.length &&
          <p className="alerta chico">Un insumo va una sola vez: suma las cantidades en una línea.</p>}
        <div><button className="primario" disabled={!valida} onClick={enviar}>Enviar solicitud</button></div>
      </section>

      <section className="panel bloque">
        <h2>Solicitudes recientes</h2>
        {historial.length === 0 && <p className="chico">Todavía no hay solicitudes.</p>}
        {historial.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Fecha</th><th>Pedido</th><th>Estado</th></tr></thead>
            <tbody>
              {historial.map((s) => (
                <tr key={s.solicitud_id}>
                  <td>{fechaChile(s.creado_en)}<div className="chico">{s.solicitado_por}</div></td>
                  <td>{s.lineas.map((l) => <div key={l.insumo_id}>{nombre(insumos, l.insumo_id)}: {Number(l.cantidad)}</div>)}
                    {s.motivo && <div className="chico">{s.motivo}</div>}</td>
                  <td>{ESTADO[s.estado] || s.estado}{s.motivo_rechazo && <div className="chico">{s.motivo_rechazo}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}

export function SolicitudesPorAprobar({ sucursal, insumos, ejecutar, alCambiar }) {
  const [pendientes, setPendientes] = useState([])
  const [proveedores, setProveedores] = useState([])

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const [s, p] = await Promise.all([leer(`${BASE}/${sucursal}/solicitudes`), leer(`${BASE}/${sucursal}/proveedores`)])
    setPendientes(s)
    setProveedores(p)
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  async function hacer(intencion, ruta, cuerpo, exito) {
    await ejecutar(intencion, ruta, cuerpo, exito)
    await cargar()
    if (alCambiar) await alCambiar()
  }

  if (pendientes.length === 0) return null
  return (
    <div className="panel bloque">
      <h2>Solicitudes de compra</h2>
      <p className="chico">Al convertirla se crea una orden en borrador con las cantidades pedidas; después se aprueba como cualquier orden.</p>
      <ul className="lista">
        {pendientes.map((s) => (
          <li key={s.solicitud_id}>
            <span>
              {s.lineas.map((l) => `${nombre(insumos, l.insumo_id)}: ${Number(l.cantidad)}`).join(' · ')}
              <div className="chico">{s.solicitado_por} · {fechaChile(s.creado_en)}{s.motivo && ` · ${s.motivo}`}</div>
            </span>
            <ResolverSolicitud solicitud={s} proveedores={proveedores} hacer={hacer} />
          </li>
        ))}
      </ul>
    </div>
  )
}

function ResolverSolicitud({ solicitud, proveedores, hacer }) {
  const [proveedor, setProveedor] = useState('')
  const [motivo, setMotivo] = useState('')
  const intento = useRef(crypto.randomUUID())
  const id = solicitud.solicitud_id
  return (
    <div className="bloque">
      <div className="fila">
        <select aria-label="Proveedor" value={proveedor} onChange={(e) => setProveedor(e.target.value)} style={{ maxWidth: 220 }}>
          <option value="">Proveedor…</option>
          {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
        </select>
        <button className="primario" disabled={!proveedor}
          onClick={() => hacer(`convertir:${intento.current}`, `${BASE}/solicitudes/${id}/orden`, { proveedor_id: proveedor },
            'Orden de compra creada en borrador: apruébala en «Órdenes de compra por aprobar».')}>Crear orden</button>
      </div>
      <div className="fila">
        <input aria-label="Motivo del rechazo" placeholder="Motivo para rechazar" value={motivo} onChange={(e) => setMotivo(e.target.value)} style={{ maxWidth: 220 }} />
        <button className="peligro" disabled={!motivo.trim()}
          onClick={() => hacer(`rechazar:${id}`, `${BASE}/solicitudes/${id}/rechazo`, { motivo: motivo.trim() }, 'Solicitud rechazada.')}>Rechazar</button>
      </div>
    </div>
  )
}
