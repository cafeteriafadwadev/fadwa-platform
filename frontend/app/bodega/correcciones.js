'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { cantidad, problemaCorreccionCantidad, problemaCorreccionImporte, rangoPeriodo } from '../../lib/bodega.js'
import { pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/correcciones'
const hoyChile = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Santiago' })
const FECHA = new Intl.DateTimeFormat('es-CL', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Santiago' })

// Correcciones de supervisor (RF-071, ADR-0016). Solo la supervisión autorizada rebaja lo que se reconoce de una
// factura y corrige lo ya recibido; Administración, finanzas y gerencia ven el historial. Nada se borra: cada
// corrección queda con el valor de antes y el de después, el motivo, quién y cuándo.
export function Correcciones({ sucursal, roles, ejecutar }) {
  const corrige = roles.includes('supervisor')
  const [datos, setDatos] = useState(null)
  const [historial, setHistorial] = useState([])
  const [error, setError] = useState('')
  // Reporte diario o mensual de cada corrección (Gerencia, 2026-12-13).
  const [tipo, setTipo] = useState('dia')
  const [dia, setDia] = useState(hoyChile)
  const [mes, setMes] = useState(() => hoyChile().slice(0, 7))
  const rango = rangoPeriodo(tipo, tipo === 'dia' ? dia : mes)
  const filtro = rango ? `?desde=${rango.desde}&hasta=${rango.hasta}` : ''

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const [h, d] = await Promise.all([api(`${BASE}/${sucursal}/historial${filtro}`), corrige ? api(`${BASE}/${sucursal}`) : null])
      if (h.estado === 200) { setHistorial(h.datos); setError('') } else setError(mensajeError(h.estado, h.datos))
      if (d && d.estado === 200) setDatos(d.datos)
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [sucursal, corrige, filtro])
  useEffect(() => { cargar() }, [cargar])

  async function hacer(...args) {
    const ok = await ejecutar(...args)
    if (ok) await cargar()
    return ok
  }

  return (
    <div className="bloque">
      {error && <div className="aviso error" role="alert">{error}</div>}
      {corrige && !datos && !error && <p className="chico">Cargando…</p>}
      {corrige && datos && <CorregirRecibido recepciones={datos.recepciones} hacer={hacer} />}
      {corrige && datos && <RebajarImporte facturas={datos.facturas} hacer={hacer} />}
      <section className="panel">
        <h2>Reporte de correcciones</h2>
        <p className="chico">Cada corrección queda con lo que decía antes, lo nuevo, el motivo, quién la hizo y cuándo. Nada se borra.</p>
        <div className="fila">
          <label>Reporte
            <select value={tipo} onChange={(e) => setTipo(e.target.value)}>
              <option value="dia">Del día</option>
              <option value="mes">Del mes</option>
            </select>
          </label>
          {tipo === 'dia'
            ? <label>Día<input type="date" value={dia} onChange={(e) => setDia(e.target.value)} /></label>
            : <label>Mes<input type="month" value={mes} onChange={(e) => setMes(e.target.value)} /></label>}
        </div>
        {historial.length === 0 && <p className="chico">No hay correcciones en ese período.</p>}
        {historial.length > 0 && <p className="chico">{historial.length} {historial.length === 1 ? 'corrección' : 'correcciones'}.</p>}
        {historial.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Fecha</th><th>Qué</th><th>Antes</th><th>Después</th><th>Motivo</th><th>Quién</th></tr></thead>
            <tbody>
              {historial.map((h) => (
                <tr key={h.correccion_id}>
                  <td>{FECHA.format(new Date(h.creado_en))}</td>
                  <td>{h.tipo === 'cantidad'
                    ? <>Recibido de {h.nombre}<div className="chico">{h.proveedor} · ajuste de {cantidad(h.movimiento, h.unidad)} en el inventario</div></>
                    : <>Factura {h.folio}<div className="chico">{h.proveedor} · el documento dice {pesos(h.documento_clp)}</div></>}</td>
                  <td>{h.tipo === 'importe' ? pesos(h.anterior) : Number(h.anterior).toLocaleString('es-CL')}</td>
                  <td>{h.tipo === 'importe' ? pesos(h.nueva) : Number(h.nueva).toLocaleString('es-CL')}</td>
                  <td>{h.motivo}</td>
                  <td>{h.usuario}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <a href={urlApi(`${BASE}/${sucursal}/historial.csv${filtro}`)} download>Descargar para Excel</a>
      </section>
    </div>
  )
}

function CorregirRecibido({ recepciones, hacer }) {
  const [elegida, setElegida] = useState('')
  const [nueva, setNueva] = useState('')
  const [motivo, setMotivo] = useState('')
  const fila = recepciones.find((r) => `${r.recepcion_id}/${r.linea}` === elegida)
  const problema = fila ? problemaCorreccionCantidad({ nueva, actual: fila.actual, motivo }) : 'Elige qué llegó.'

  async function enviar(e) {
    e.preventDefault()
    if (problema) return
    const ok = await hacer('corregir-recepcion', `${BASE}/recepciones/${fila.recepcion_id}/lineas/${fila.linea}`,
      { nueva: nueva.replace(',', '.'), motivo: motivo.trim() },
      (d) => `Corregido: ${fila.nombre} pasó de ${Number(d.anterior).toLocaleString('es-CL')} a ${Number(d.nueva).toLocaleString('es-CL')}. El inventario se ajustó en ${cantidad(d.movimiento, fila.unidad)}.`)
    if (ok) { setElegida(''); setNueva(''); setMotivo('') }
  }

  return (
    <section className="panel">
      <h2>Corregir lo recibido</h2>
      <p className="chico">Para cuando se anotó mal cuánto llegó. Se escribe en las mismas unidades de la recepción. Lo anotado antes no se borra: el inventario se ajusta con un movimiento aparte.</p>
      {recepciones.length === 0 && <p className="chico">No hay recepciones en los últimos 30 días.</p>}
      {recepciones.length > 0 && (
        <form onSubmit={enviar} className="fila">
          <label>Qué llegó
            <select value={elegida} onChange={(e) => setElegida(e.target.value)}>
              <option value="">Elegir…</option>
              {recepciones.filter((r) => r.corregible).map((r) => (
                <option key={`${r.recepcion_id}/${r.linea}`} value={`${r.recepcion_id}/${r.linea}`}>
                  {r.fecha} · {r.nombre} · {r.proveedor} · {Number(r.actual).toLocaleString('es-CL')}
                  {Number(r.actual) !== Number(r.original) ? ` (antes ${Number(r.original).toLocaleString('es-CL')})` : ''}
                </option>
              ))}
            </select>
          </label>
          <label>Cantidad correcta
            <input inputMode="decimal" value={nueva} onChange={(e) => setNueva(e.target.value)} />
          </label>
          <label>Motivo
            <input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ej.: llegó una caja menos" />
          </label>
          <button className="primario" disabled={!!problema}>Corregir</button>
          {fila && problema && <p className="chico">{problema}</p>}
        </form>
      )}
    </section>
  )
}

function RebajarImporte({ facturas, hacer }) {
  const [elegida, setElegida] = useState('')
  const [nuevo, setNuevo] = useState('')
  const [motivo, setMotivo] = useState('')
  const fila = facturas.find((f) => f.factura_id === elegida)
  const problema = fila ? problemaCorreccionImporte({ nuevo, reconocido: fila.reconocido_clp, motivo }) : 'Elige la factura.'

  async function enviar(e) {
    e.preventDefault()
    if (problema) return
    const monto = Number(nuevo.replace(/\D/g, ''))
    const ok = await hacer('corregir-importe', `${BASE}/facturas/${fila.factura_id}`, { nuevo_clp: monto, motivo: motivo.trim() },
      (d) => `Rebajado: de la factura ${fila.folio} se reconocen ${pesos(d.nuevo_clp)} (el documento dice ${pesos(d.documento_clp)}). La diferencia se gestiona con el proveedor.`)
    if (ok) { setElegida(''); setNuevo(''); setMotivo('') }
  }

  return (
    <section className="panel">
      <h2>Rebajar lo que se reconoce de una factura</h2>
      <p className="chico">Solo hacia abajo, por ejemplo si cobraron más de lo pactado. La factura no cambia: la diferencia se pide al proveedor con una nota de crédito.</p>
      {facturas.length === 0 && <p className="chico">No hay facturas recientes de este local.</p>}
      {facturas.length > 0 && (
        <>
          <table className="tabla">
            <thead><tr><th>Factura</th><th>Proveedor</th><th>Dice el documento</th><th>Se reconoce</th></tr></thead>
            <tbody>
              {facturas.map((f) => (
                <tr key={f.factura_id}>
                  <td>{f.folio}</td><td>{f.proveedor}</td>
                  <td>{f.documento_clp === null ? 'Sin total' : pesos(f.documento_clp)}</td>
                  <td>{f.reconocido_clp === null ? '—' : pesos(f.reconocido_clp)}
                    {f.corregida && <div className="alerta chico">Rebajada en {pesos(f.diferencia_clp)}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <form onSubmit={enviar} className="fila">
            <label>Factura
              <select value={elegida} onChange={(e) => setElegida(e.target.value)}>
                <option value="">Elegir…</option>
                {facturas.filter((f) => f.documento_clp !== null).map((f) => (
                  <option key={f.factura_id} value={f.factura_id}>{f.folio} · {f.proveedor} · {pesos(f.reconocido_clp)}</option>
                ))}
              </select>
            </label>
            <label>Monto que se reconoce
              <input inputMode="numeric" value={nuevo} onChange={(e) => setNuevo(e.target.value)} placeholder="$" />
            </label>
            <label>Motivo
              <input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ej.: precio distinto al pactado" />
            </label>
            <button className="primario" disabled={!!problema}>Rebajar</button>
            {fila && problema && <p className="chico">{problema}</p>}
          </form>
        </>
      )}
    </section>
  )
}
