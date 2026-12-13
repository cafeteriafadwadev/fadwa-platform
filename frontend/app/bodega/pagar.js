'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { montoPesos, periodoInicial, problemasPago } from '../../lib/bodega.js'
import { pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/pagos-proveedores'
const MEDIOS = { transferencia: 'Transferencia', cheque: 'Cheque', efectivo: 'Efectivo', tarjeta: 'Tarjeta' }
const ALERTAS = {
  sin_total: 'Falta el total', sin_vencimiento: 'Sin fecha de vencimiento', vencida: 'Vencida', con_reclamo: 'Con reclamo abierto',
  con_diferencias: 'Con diferencias por aprobar', a_favor: 'El proveedor nos debe',
  rebajada: 'Rebajada por supervisión: pedir nota de crédito',
}
const hoyChile = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Santiago' })

// Cuentas por pagar (RF-034, ADR-0013): lo que se debe a cada proveedor y los pagos ya hechos.
// El sistema solo los anota: no transfiere dinero ni mueve la caja.
export function Pagar({ sucursal, roles, ejecutar }) {
  const [datos, setDatos] = useState(null)
  const [proveedores, setProveedores] = useState([])
  const [error, setError] = useState('')
  const paga = roles.includes('administracion') || roles.includes('finanzas')

  const cargar = useCallback(async () => {
    try {
      const r = await api(BASE)
      if (r.estado === 200) { setDatos(r.datos); setError('') } else setError(mensajeError(r.estado, r.datos))
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [])

  useEffect(() => { cargar() }, [cargar])
  useEffect(() => {
    if (sucursal) api(`/cafeteria/abastecimiento/${sucursal}/proveedores`).then((r) => r.estado === 200 && setProveedores(r.datos)).catch(() => {})
  }, [sucursal])

  async function hacer(...args) {
    const ok = await ejecutar(...args)
    await cargar()
    return ok
  }

  if (error && !datos) return <div className="aviso error" role="alert">{error}</div>
  if (!datos) return <p className="chico">Cargando…</p>
  const t = datos.totales
  return (
    <div className="bloque">
      <section className="panel">
        <h2>Lo que se debe a proveedores</h2>
        <p>Por pagar <strong>{pesos(t.por_pagar_clp)}</strong> · Vencido <strong className={t.vencido_clp ? 'alerta' : ''}>{pesos(t.vencido_clp)}</strong>
          {' '}· Anticipos por usar <strong>{pesos(t.anticipos_clp)}</strong>
          {t.a_favor_clp > 0 && <> · Nos deben <strong>{pesos(t.a_favor_clp)}</strong></>}</p>
        {t.facturas_sin_total > 0 && <p className="alerta">{t.facturas_sin_total} factura(s) sin total: no están sumadas en «Por pagar».</p>}
      </section>
      <FacturasPorPagar facturas={datos.facturas} paga={paga} hacer={hacer} />
      {paga && <NuevoPago facturas={datos.facturas} proveedores={proveedores} hacer={hacer} />}
      <PagosHechos pagos={datos.pagos} facturas={datos.facturas} paga={paga} hacer={hacer} />
      <Planilla />
    </div>
  )
}

function FacturasPorPagar({ facturas, paga, hacer }) {
  const [editando, setEditando] = useState('')
  return (
    <section className="panel">
      <h2>Facturas por pagar</h2>
      {facturas.length === 0 && <p className="chico">No hay facturas pendientes.</p>}
      {facturas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Proveedor y folio</th><th>Vence</th><th>Total</th><th>Rebajado / pagado</th><th>Se debe</th><th /></tr></thead>
          <tbody>
            {facturas.map((f) => (
              <tr key={f.factura_id}>
                <td>{f.proveedor}<div className="chico">Folio {f.folio}</div>
                  {f.alertas.map((a) => <div key={a} className="chico alerta">{ALERTAS[a] || a}{a === 'rebajada' ? ` (${pesos(f.por_reclamar_clp)})` : ''}</div>)}</td>
                <td>{f.fecha_vencimiento || '—'}</td>
                <td>{pesos(f.monto_total_clp)}</td>
                <td>{pesos(f.notas_credito_clp)} / {pesos(f.pagado_clp)}</td>
                <td><strong>{pesos(f.saldo_clp)}</strong></td>
                <td>
                  {paga && editando !== f.factura_id && <button onClick={() => setEditando(f.factura_id)}>{f.saldo_clp === null ? 'Completar' : 'Vencimiento'}</button>}
                  {editando === f.factura_id && <DatosFactura factura={f} hacer={hacer} cerrar={() => setEditando('')} />}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

function DatosFactura({ factura, hacer, cerrar }) {
  const [vence, setVence] = useState(factura.fecha_vencimiento || '')
  const [total, setTotal] = useState('')
  const monto = montoPesos(total)
  const malTotal = total.trim() !== '' && monto === null
  return (
    <div className="bloque">
      <label>Vence<input type="date" value={vence} onChange={(e) => setVence(e.target.value)} /></label>
      {factura.saldo_clp === null && <label>Total de la factura $<input inputMode="numeric" value={total} onChange={(e) => setTotal(e.target.value)} /></label>}
      <div className="fila">
        <button className="primario" disabled={malTotal || (!vence && monto === null)} onClick={async () => {
          const cuerpo = { ...(vence ? { fecha_vencimiento: vence } : {}), ...(monto !== null ? { monto_total_clp: monto } : {}) }
          if (await hacer(`factura-datos:${crypto.randomUUID()}`, `${BASE}/facturas/${factura.factura_id}/datos`, cuerpo, 'Factura actualizada.')) cerrar()
        }}>Guardar</button>
        <button onClick={cerrar}>Cancelar</button>
      </div>
    </div>
  )
}

/** Montos escritos junto a cada factura → aplicaciones del pago (monto null si está mal escrito). */
function aplicacionesDe(facturas, montos) {
  return facturas.filter((f) => String(montos[f.factura_id] || '').trim() !== '')
    .map((f) => ({ factura_id: f.factura_id, monto_clp: montoPesos(montos[f.factura_id]), maximo: f.saldo_clp }))
}

function ElegirFacturas({ facturas, montos, setMontos }) {
  return (
    <table className="tabla">
      <thead><tr><th>Factura</th><th>Se debe</th><th>Cuánto cubre este pago</th></tr></thead>
      <tbody>
        {facturas.map((f) => (
          <tr key={f.factura_id}>
            <td>Folio {f.folio}<div className="chico">vence {f.fecha_vencimiento || 'sin fecha'}</div></td>
            <td>{pesos(f.saldo_clp)}</td>
            <td><div className="fila"><input inputMode="numeric" aria-label={`Monto para la factura ${f.folio}`} style={{ maxWidth: 130 }} value={montos[f.factura_id] || ''}
              onChange={(e) => setMontos((m) => ({ ...m, [f.factura_id]: e.target.value }))} />
              <button onClick={() => setMontos((m) => ({ ...m, [f.factura_id]: String(f.saldo_clp) }))}>Todo</button></div></td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function NuevoPago({ facturas, proveedores, hacer }) {
  const vacio = { proveedor_id: '', fecha: hoyChile(), medio: 'transferencia', comprobante: '', monto: '', nota: '' }
  const [f, setF] = useState(vacio)
  const [montos, setMontos] = useState({})
  const [ocupado, setOcupado] = useState(false)
  const intento = useRef(crypto.randomUUID())
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))
  const suyas = facturas.filter((x) => x.proveedor_id === f.proveedor_id && x.saldo_clp > 0)
  const aplicaciones = aplicacionesDe(suyas, montos)
  const aplicado = aplicaciones.reduce((s, a) => s + (a.monto_clp || 0), 0)
  // Sin escribir el monto, el pago es por lo que cubre; si se escribe más, el resto queda como anticipo.
  const monto = f.monto.trim() === '' ? aplicado || null : montoPesos(f.monto)
  const problemas = f.proveedor_id ? problemasPago({ comprobante: f.comprobante, monto, aplicaciones }) : []

  async function registrar() {
    setOcupado(true)
    const cuerpo = { proveedor_id: f.proveedor_id, fecha: f.fecha, medio: f.medio, comprobante: f.comprobante.trim(), monto_clp: monto,
      aplicaciones: aplicaciones.map(({ factura_id, monto_clp }) => ({ factura_id, monto_clp })), nota: f.nota.trim() || null }
    const ok = await hacer(`pago:${intento.current}:${JSON.stringify(cuerpo)}`, BASE, cuerpo,
      (d) => `Pago de ${pesos(d.monto_clp)} anotado.${d.anticipo_clp > 0 ? ` Quedan ${pesos(d.anticipo_clp)} como anticipo.` : ''}`)
    if (ok) { intento.current = crypto.randomUUID(); setF(vacio); setMontos({}) }
    setOcupado(false)
  }

  return (
    <section className="panel bloque">
      <h2>Anotar un pago hecho</h2>
      <p className="chico">Aquí se anota un pago que ya hiciste en el banco o en efectivo. El sistema no transfiere dinero.</p>
      <div className="campos">
        <label>Proveedor
          <select value={f.proveedor_id} onChange={(e) => { setF((x) => ({ ...x, proveedor_id: e.target.value })); setMontos({}) }}>
            <option value="">Elegir…</option>
            {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
          </select>
        </label>
        <label>Fecha del pago<input type="date" max={hoyChile()} value={f.fecha} onChange={set('fecha')} /></label>
        <label>Cómo se pagó
          <select value={f.medio} onChange={set('medio')}>{Object.entries(MEDIOS).map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select>
        </label>
        <label>N° de comprobante<input value={f.comprobante} maxLength={80} onChange={set('comprobante')} /></label>
        <label>Total pagado $<input inputMode="numeric" placeholder={aplicado ? String(aplicado) : ''} value={f.monto} onChange={set('monto')} /></label>
        <label>Nota (opcional)<input maxLength={500} value={f.nota} onChange={set('nota')} /></label>
      </div>
      {f.medio === 'efectivo' && <p className="chico alerta">Si el efectivo salió de una caja, anótalo también como egreso en «Turno de caja»: este registro no mueve la caja.</p>}
      {f.proveedor_id && suyas.length === 0 && <p className="chico">Ese proveedor no tiene facturas por pagar: lo que anotes quedará como anticipo.</p>}
      {suyas.length > 0 && <ElegirFacturas facturas={suyas} montos={montos} setMontos={setMontos} />}
      {f.proveedor_id && monto !== null && <p>Pago por <strong>{pesos(monto)}</strong>{monto > aplicado && <> · quedan <strong>{pesos(monto - aplicado)}</strong> como anticipo</>}</p>}
      {problemas.length > 0 && <ul className="chico">{problemas.map((p) => <li key={p}>{p}</li>)}</ul>}
      <div><button className="primario" disabled={ocupado || !f.proveedor_id || !f.fecha || problemas.length > 0} onClick={registrar}>Anotar pago</button></div>
    </section>
  )
}

function PagosHechos({ pagos, facturas, paga, hacer }) {
  const [abierto, setAbierto] = useState({ id: '', modo: '' })
  const cerrar = () => setAbierto({ id: '', modo: '' })
  return (
    <section className="panel">
      <h2>Pagos hechos</h2>
      {pagos.length === 0 && <p className="chico">Todavía no hay pagos anotados.</p>}
      {pagos.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Fecha</th><th>Proveedor y comprobante</th><th>Monto</th><th>Facturas</th><th /></tr></thead>
          <tbody>
            {pagos.map((p) => (
              <tr key={p.pago_id}>
                <td>{p.fecha}<div className="chico">{p.registrado_por}</div></td>
                <td>{p.proveedor}<div className="chico">{MEDIOS[p.medio]} · {p.comprobante}</div>{p.nota && <div className="chico">{p.nota}</div>}</td>
                <td>{p.anulado ? <s>{pesos(p.monto_clp)}</s> : pesos(p.monto_clp)}
                  {p.anulado && <div className="chico alerta">Anulado: {p.motivo_anulacion}</div>}
                  {p.anticipo_clp > 0 && <div className="chico">Anticipo por usar {pesos(p.anticipo_clp)}</div>}</td>
                <td>{p.aplicaciones.map((a, i) => <div key={i} className="chico">Folio {a.folio}: {pesos(a.monto_clp)}</div>)}</td>
                <td>
                  {paga && !p.anulado && abierto.id !== p.pago_id && (
                    <div className="fila">
                      {p.anticipo_clp > 0 && <button onClick={() => setAbierto({ id: p.pago_id, modo: 'anticipo' })}>Usar anticipo</button>}
                      <button className="peligro" onClick={() => setAbierto({ id: p.pago_id, modo: 'anular' })}>Anular</button>
                    </div>
                  )}
                  {abierto.id === p.pago_id && abierto.modo === 'anular' && <Anular pago={p} hacer={hacer} cerrar={cerrar} />}
                  {abierto.id === p.pago_id && abierto.modo === 'anticipo' && (
                    <UsarAnticipo pago={p} facturas={facturas.filter((f) => f.proveedor_id === p.proveedor_id && f.saldo_clp > 0)} hacer={hacer} cerrar={cerrar} />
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

function Anular({ pago, hacer, cerrar }) {
  const [motivo, setMotivo] = useState('')
  return (
    <div className="bloque">
      <p className="chico">Lo que cubría este pago vuelve a deberse. No devuelve dinero.</p>
      <label>Motivo (mínimo 10 caracteres)<input maxLength={500} value={motivo} onChange={(e) => setMotivo(e.target.value)} /></label>
      <div className="fila">
        <button className="peligro" disabled={motivo.trim().length < 10} onClick={async () => {
          if (await hacer(`anular-pago:${pago.pago_id}:${motivo.trim()}`, `${BASE}/${pago.pago_id}/anulacion`, { motivo: motivo.trim() }, 'Pago anulado.')) cerrar()
        }}>Confirmar anulación</button>
        <button onClick={cerrar}>Volver</button>
      </div>
    </div>
  )
}

function UsarAnticipo({ pago, facturas, hacer, cerrar }) {
  const [montos, setMontos] = useState({})
  const intento = useRef(crypto.randomUUID())
  const aplicaciones = aplicacionesDe(facturas, montos)
  const total = aplicaciones.reduce((s, a) => s + (a.monto_clp || 0), 0)
  const valido = aplicaciones.length > 0 && total <= pago.anticipo_clp && aplicaciones.every((a) => a.monto_clp !== null && a.monto_clp <= a.maximo)
  if (facturas.length === 0) return <div className="bloque"><p className="chico">Ese proveedor no tiene facturas por pagar.</p><button onClick={cerrar}>Volver</button></div>
  return (
    <div className="bloque">
      <ElegirFacturas facturas={facturas} montos={montos} setMontos={setMontos} />
      <div className="fila">
        <button className="primario" disabled={!valido} onClick={async () => {
          const cuerpo = { aplicaciones: aplicaciones.map(({ factura_id, monto_clp }) => ({ factura_id, monto_clp })) }
          if (await hacer(`anticipo:${intento.current}:${JSON.stringify(cuerpo)}`, `${BASE}/${pago.pago_id}/aplicaciones`, cuerpo, 'Anticipo aplicado.')) cerrar()
        }}>Aplicar</button>
        <button onClick={cerrar}>Volver</button>
      </div>
    </div>
  )
}

function Planilla() {
  const [periodo, setPeriodo] = useState(periodoInicial)
  const set = (k) => (e) => setPeriodo((p) => ({ ...p, [k]: e.target.value }))
  return (
    <section className="panel">
      <h2>Planilla para contabilidad</h2>
      <p className="chico">Facturas, notas de crédito y pagos del período, para abrir en Excel.</p>
      <div className="fila">
        <label>Desde<input type="date" value={periodo.desde} onChange={set('desde')} /></label>
        <label>Hasta<input type="date" value={periodo.hasta} onChange={set('hasta')} /></label>
        <a className="enlace" href={urlApi(`${BASE}/movimientos.csv?${new URLSearchParams(periodo)}`)} download>Descargar planilla</a>
      </div>
    </section>
  )
}
