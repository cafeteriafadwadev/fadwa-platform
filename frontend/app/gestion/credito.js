'use client'

import { useState } from 'react'
import { api } from '../../lib/api.js'
import { pesos } from '../../lib/formato.js'
import { abonoCreditoValido, enteroPositivo, periodoValido } from '../../lib/gestion.js'

const BASE = '/cafeteria/credito'

function periodoActual() {
  return new Date().toISOString().slice(0, 7)
}

// RF-014 (Crédito empresarial) y RF-043 (Documentación empresarial mensual), SDD-04.
// Emisión exclusivamente simulada hasta completar VT-02.
export function PanelCredito({ sucursal, puedeOperar, ejecutar }) {
  const [clienteId, setClienteId] = useState('')
  const [periodo, setPeriodo] = useState(periodoActual())
  const [plazoDias, setPlazoDias] = useState('30')
  const [guias, setGuias] = useState(null)
  const [cuentaCorriente, setCuentaCorriente] = useState(null)
  const [abono, setAbono] = useState({ factura_id: '', monto_clp: '', medio: 'transferencia', referencia: '' })
  const [motivoAnulacion, setMotivoAnulacion] = useState('')
  const [docVista, setDocVista] = useState(null)

  async function consultar(e) {
    if (e) e.preventDefault()
    if (!sucursal || !clienteId.trim() || !periodoValido(periodo)) return
    const cid = encodeURIComponent(clienteId.trim())
    const [rGuias, rCc] = await Promise.all([
      api(`${BASE}/${sucursal}/clientes/${cid}/guias-elegibles?periodo=${periodo}`).catch(() => null),
      api(`${BASE}/${sucursal}/clientes/${cid}/cuenta-corriente`).catch(() => null),
    ])
    if (rGuias && rGuias.estado === 200) setGuias(rGuias.datos)
    if (rCc && rCc.estado === 200) setCuentaCorriente(rCc.datos)
  }

  async function facturar() {
    if (!sucursal || !clienteId.trim() || !periodoValido(periodo)) return
    const plazo = enteroPositivo(plazoDias, true)
    if (plazo === null || plazo > 120) return
    const ok = await ejecutar(
      `cred-fact:${sucursal}:${clienteId.trim()}:${periodo}:${Date.now()}`,
      `${BASE}/${sucursal}/clientes/${encodeURIComponent(clienteId.trim())}/facturas`,
      { periodo, plazo_dias: plazo, modo: 'simulado' },
      (d) => `Factura simulada ${d.factura_id || ''} emitida (${pesos(d.total_clp)}). Sin validez tributaria.`,
    )
    if (ok) consultar()
  }

  async function registrarAbono(e) {
    e.preventDefault()
    if (!abonoCreditoValido(abono)) return
    const ok = await ejecutar(
      `cred-abono:${abono.factura_id.trim()}:${abono.referencia.trim()}:${Date.now()}`,
      `${BASE}/facturas/${encodeURIComponent(abono.factura_id.trim())}/abonos`,
      {
        monto_clp: enteroPositivo(abono.monto_clp),
        medio: abono.medio,
        referencia: abono.referencia.trim(),
      },
      () => `Abono registrado en factura ${abono.factura_id.trim()}.`,
    )
    if (ok) {
      setAbono({ factura_id: '', monto_clp: '', medio: 'transferencia', referencia: '' })
      consultar()
    }
  }

  async function anularFactura(facturaId) {
    const motivo = motivoAnulacion.trim() || 'Anulación solicitada desde Gestión'
    const ok = await ejecutar(
      `cred-anular:${facturaId}:${Date.now()}`,
      `${BASE}/facturas/${encodeURIComponent(facturaId)}/anulacion`,
      { motivo },
      () => `Factura ${facturaId} anulada.`,
    )
    if (ok) { setMotivoAnulacion(''); consultar() }
  }

  async function verDocumento(facturaId) {
    const r = await api(`${BASE}/facturas/${encodeURIComponent(facturaId)}/documento`).catch(() => null)
    if (r && r.estado === 200) setDocVista(r.datos)
  }

  const facturas = cuentaCorriente?.facturas || []
  const listaGuias = guias?.guias || []

  return (
    <div className="bloque">
      <div className="aviso" role="note">
        <strong>Modo simulación (VT-02):</strong> el crédito empresarial (RF-014) y la facturación mensual (RF-043)
        generan documentos simulados sin validez tributaria hasta conectar el emisor real.
      </div>

      <section className="panel bloque">
        <h2>Crédito empresarial y facturación mensual (RF-014 · RF-043 · SDD-04)</h2>
        <form className="fila" onSubmit={consultar}>
          <input placeholder="ID cliente empresa" value={clienteId} onChange={(e) => setClienteId(e.target.value)} />
          <input placeholder="Periodo YYYY-MM" value={periodo} onChange={(e) => setPeriodo(e.target.value)} />
          <input placeholder="Plazo días (0-120)" value={plazoDias} onChange={(e) => setPlazoDias(e.target.value)} />
          <button className="primario" type="submit" disabled={!clienteId.trim() || !periodoValido(periodo)}>Consultar cliente</button>
          {puedeOperar && (
            <button type="button" onClick={facturar} disabled={!clienteId.trim() || !periodoValido(periodo)}>
              Facturar período (simulado)
            </button>
          )}
        </form>

        {guias && (
          <div>
            <h3>Guías elegibles ({listaGuias.length}) · Total {pesos(guias.total_clp ?? 0)}</h3>
            {listaGuias.length === 0 ? <p className="chico">Sin guías elegibles para este período.</p> : (
              <table className="tabla">
                <thead><tr><th>Guía</th><th>Cuenta</th><th>Monto</th></tr></thead>
                <tbody>
                  {listaGuias.map((g) => (
                    <tr key={g.id || g.guia_id}>
                      <td>{g.id || g.guia_id}</td>
                      <td className="chico">{g.cuenta_id || '—'}</td>
                      <td>{pesos(g.monto_clp)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {cuentaCorriente && (
          <div className="bloque">
            <h3>Cuenta corriente · Saldo pendiente: {pesos(cuentaCorriente.saldo_pendiente_clp ?? 0)}</h3>
            {puedeOperar && facturas.length > 0 && (
              <input placeholder="Motivo para anulación de factura" value={motivoAnulacion} onChange={(e) => setMotivoAnulacion(e.target.value)} />
            )}
            {facturas.length === 0 ? <p className="chico">Sin facturas registradas para este cliente.</p> : (
              <table className="tabla">
                <thead><tr><th>Factura</th><th>Período</th><th>Total / Saldo</th><th>Estado</th><th /></tr></thead>
                <tbody>
                  {facturas.map((f) => (
                    <tr key={f.id}>
                      <td><strong>{f.id}</strong></td>
                      <td>{f.periodo}</td>
                      <td>{pesos(f.total_clp)} · saldo {pesos(f.saldo_clp ?? 0)}</td>
                      <td>{f.estado}</td>
                      <td className="fila">
                        <button onClick={() => verDocumento(f.id)}>Ver doc.</button>
                        {puedeOperar && f.estado !== 'anulada' && (
                          <button onClick={() => anularFactura(f.id)}>Anular</button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        )}

        {puedeOperar && (
          <form className="fila" onSubmit={registrarAbono}>
            <input placeholder="Factura ID" value={abono.factura_id} onChange={(e) => setAbono({ ...abono, factura_id: e.target.value })} />
            <input placeholder="Monto abono CLP" value={abono.monto_clp} onChange={(e) => setAbono({ ...abono, monto_clp: e.target.value })} />
            <select value={abono.medio} onChange={(e) => setAbono({ ...abono, medio: e.target.value })}>
              <option value="transferencia">Transferencia</option>
              <option value="cheque">Cheque</option>
              <option value="efectivo">Efectivo</option>
              <option value="otro">Otro</option>
            </select>
            <input placeholder="Referencia (mín. 3)" value={abono.referencia} onChange={(e) => setAbono({ ...abono, referencia: e.target.value })} />
            <button className="primario" type="submit" disabled={!abonoCreditoValido(abono)}>Registrar abono</button>
          </form>
        )}

        {docVista && (
          <pre className="chico">{JSON.stringify(docVista, null, 2)}</pre>
        )}
      </section>
    </div>
  )
}
