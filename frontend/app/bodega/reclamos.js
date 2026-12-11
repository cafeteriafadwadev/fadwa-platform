'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { excedeSaldo, montoPesos } from '../../lib/bodega.js'
import { fechaChile, pesos } from '../../lib/formato.js'

const BASE = '/cafeteria/abastecimiento'
const dinero = (v) => (v === null || v === undefined ? 'sin total' : pesos(Number(v)))

// Reclamos al proveedor y notas de crédito (RF-033). Una nota de crédito rebaja lo que se le debe a
// la factura y cierra el reclamo que cubre; nunca suma ni resta inventario.
export function Reclamos({ roles, ejecutar, version }) {
  const [facturas, setFacturas] = useState([])
  const [reclamos, setReclamos] = useState([])
  const [abierta, setAbierta] = useState(null) // { factura_id, modo: 'reclamo' | 'nota' }
  const registra = roles.includes('administracion') || roles.includes('finanzas')
  const desiste = roles.includes('administracion')

  const cargar = useCallback(async () => {
    const leer = (ruta) => api(ruta).then((r) => (r.estado === 200 ? r.datos : [])).catch(() => [])
    const [f, r] = await Promise.all([leer(`${BASE}/facturas`), leer(`${BASE}/reclamos`)])
    setFacturas(f)
    setReclamos(r)
  }, [])

  useEffect(() => { cargar() }, [cargar, version])

  async function hacer(intencion, ruta, cuerpo, exito) {
    const ok = await ejecutar(intencion, ruta, cuerpo, exito)
    await cargar()
    return ok
  }

  return (
    <>
      <section className="panel bloque">
        <h2>Facturas y notas de crédito</h2>
        <p className="chico">El saldo es el total de la factura menos las notas de crédito del proveedor; lo ya pagado se ve en «Pagar a proveedores». Si una factura llegó con cobros de más o mercadería en mal estado, abre un reclamo: queda pendiente hasta que llegue la nota de crédito.</p>
        {facturas.length === 0 && <p className="chico">Todavía no hay facturas registradas.</p>}
        {facturas.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Proveedor</th><th>Folio</th><th>Total</th><th>Notas de crédito</th><th>Saldo</th><th /></tr></thead>
            <tbody>
              {facturas.map((f) => (
                <tr key={f.factura_id}>
                  <td>{f.proveedor}<div className="chico">{f.fecha_emision || 'sin fecha'}</div></td>
                  <td>{f.folio}{f.reclamos_abiertos > 0 && <div className="alerta chico">{f.reclamos_abiertos} reclamo(s) abierto(s)</div>}</td>
                  <td>{dinero(f.monto_total_clp)}</td>
                  <td>{f.notas_credito_clp ? `− ${pesos(f.notas_credito_clp)}` : '—'}</td>
                  <td><strong>{dinero(f.saldo_clp)}</strong></td>
                  <td>
                    {registra && abierta?.factura_id !== f.factura_id && (
                      <div className="fila">
                        <button onClick={() => setAbierta({ factura_id: f.factura_id, modo: 'reclamo' })}>Reclamar</button>
                        <button onClick={() => setAbierta({ factura_id: f.factura_id, modo: 'nota' })}>Nota de crédito</button>
                      </div>
                    )}
                    {abierta?.factura_id === f.factura_id && (
                      <FormularioMonto factura={f} modo={abierta.modo} hacer={hacer} cerrar={() => setAbierta(null)} />
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel bloque">
        <h2>Reclamos abiertos</h2>
        {reclamos.length === 0 && <p className="chico">No hay reclamos pendientes.</p>}
        {reclamos.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Proveedor y factura</th><th>Motivo</th><th>Reclamado</th><th>Acreditado</th><th /></tr></thead>
            <tbody>
              {reclamos.map((r) => (
                <tr key={r.reclamo_id}>
                  <td>{r.proveedor}<div className="chico">Folio {r.folio} · {fechaChile(r.creado_en)}</div></td>
                  <td>{r.motivo}</td>
                  <td>{pesos(Number(r.monto_clp))}</td>
                  <td>{r.acreditado_clp ? pesos(Number(r.acreditado_clp)) : '—'}</td>
                  <td>{desiste && <Desistir reclamo={r} hacer={hacer} />}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}

function FormularioMonto({ factura, modo, hacer, cerrar }) {
  const [monto, setMonto] = useState('')
  const [motivo, setMotivo] = useState('')
  const [folio, setFolio] = useState('')
  const intento = useRef(crypto.randomUUID())
  const valor = montoPesos(monto)
  const excede = excedeSaldo(valor, factura.saldo_clp)
  const nota = modo === 'nota'
  const valida = valor !== null && !excede && (nota ? folio.trim() : motivo.trim())
  async function enviar() {
    const ok = nota
      ? await hacer(`nota-credito:${intento.current}`, `${BASE}/notas-credito`,
        { proveedor_id: factura.proveedor_id, factura_id: factura.factura_id, folio: folio.trim(), monto_total_clp: valor, motivo: motivo.trim() },
        (d) => (d.repetida ? 'Esa nota de crédito ya estaba registrada; no se duplicó.'
          : d.estado_reclamo === 'acreditado' ? 'Nota de crédito registrada: el reclamo quedó cubierto y cerrado.'
            : d.estado_reclamo === 'abierto' ? 'Nota de crédito registrada: cubre parte del reclamo, que sigue abierto.'
              : 'Nota de crédito registrada.'))
      : await hacer(`reclamo:${intento.current}`, `${BASE}/facturas/${factura.factura_id}/reclamos`,
        { monto_clp: valor, motivo: motivo.trim() }, 'Reclamo abierto: queda pendiente hasta la nota de crédito del proveedor.')
    if (ok) cerrar()
  }
  return (
    <div className="bloque">
      {nota && <label>Folio de la nota de crédito<input value={folio} onChange={(e) => setFolio(e.target.value)} /></label>}
      <label>{nota ? 'Monto total $' : 'Monto reclamado $'}<input inputMode="numeric" value={monto} onChange={(e) => setMonto(e.target.value)} /></label>
      <label>{nota ? 'Motivo (opcional)' : 'Motivo'}<input value={motivo} onChange={(e) => setMotivo(e.target.value)} /></label>
      {monto !== '' && valor === null && <p className="alerta chico">Escribe un monto en pesos, sin decimales.</p>}
      {excede && <p className="alerta chico">Supera el saldo de la factura ({dinero(factura.saldo_clp)}).</p>}
      <div className="fila">
        <button className="primario" disabled={!valida} onClick={enviar}>{nota ? 'Registrar nota' : 'Abrir reclamo'}</button>
        <button onClick={cerrar}>Volver</button>
      </div>
    </div>
  )
}

function Desistir({ reclamo, hacer }) {
  const [abierto, setAbierto] = useState(false)
  const [motivo, setMotivo] = useState('')
  if (!abierto) return <button className="peligro" onClick={() => setAbierto(true)}>Desistir</button>
  return (
    <div className="fila">
      <input placeholder="Motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} style={{ maxWidth: 200 }} />
      <button className="peligro" disabled={!motivo.trim()}
        onClick={async () => { await hacer(`desistir:${reclamo.reclamo_id}`, `${BASE}/reclamos/${reclamo.reclamo_id}/desistimiento`, { motivo: motivo.trim() }, 'Reclamo cerrado sin nota de crédito.'); setAbierto(false) }}>
        Confirmar
      </button>
      <button onClick={() => setAbierto(false)}>Volver</button>
    </div>
  )
}
