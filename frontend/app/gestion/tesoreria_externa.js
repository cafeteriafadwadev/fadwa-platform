'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '../../lib/api.js'
import { fechaChile, pesos } from '../../lib/formato.js'
import { enteroPositivo, lineaGetnetValida } from '../../lib/gestion.js'

const BASE_GETNET = '/cafeteria/conciliacion-getnet'
const BASE_DOC = '/cafeteria/documentos-venta'

function hoyIso() {
  return new Date().toISOString().slice(0, 10)
}

// RF-041 (Conciliación Getnet, SDD-02/11) y RF-042 (Documento de venta simulado, SDD-02).
// Ambos operan exclusivamente en modo simulado hasta cerrar VT-01 y VT-03.
export function PanelTesoreriaExterna({ sucursal, puedeOperar, ejecutar }) {
  const [todas, setTodas] = useState(false)
  const [estadoGetnet, setEstadoGetnet] = useState(null)
  const [sinLiquidar, setSinLiquidar] = useState([])
  const [desde, setDesde] = useState(hoyIso())
  const [hasta, setHasta] = useState(hoyIso())
  const [lote, setLote] = useState({
    fecha_liquidacion: hoyIso(),
    referencia: '',
    tipo: 'venta',
    monto_clp: '',
    comision_clp: '0',
    estado: 'aprobada',
  })
  const [motivoDecision, setMotivoDecision] = useState('')

  // RF-042: documentos de venta por cuenta y emisión simulada por pago
  const [cuentaId, setCuentaId] = useState('')
  const [docsCuenta, setDocsCuenta] = useState(null)
  const [pagoId, setPagoId] = useState('')
  const [resultadoEmisor, setResultadoEmisor] = useState('emitido')

  const cargarGetnet = useCallback(async () => {
    if (!sucursal) return
    const [rEstado, rSin] = await Promise.all([
      api(`${BASE_GETNET}/${sucursal}?todas=${todas}`).catch(() => null),
      api(`${BASE_GETNET}/${sucursal}/pagos-sin-liquidar?desde=${desde}&hasta=${hasta}`).catch(() => null),
    ])
    if (rEstado && rEstado.estado === 200) setEstadoGetnet(rEstado.datos)
    if (rSin && rSin.estado === 200) setSinLiquidar(rSin.datos.pagos || [])
  }, [sucursal, todas, desde, hasta])

  useEffect(() => { cargarGetnet() }, [cargarGetnet])

  async function importarLote(e) {
    e.preventDefault()
    if (!lineaGetnetValida(lote)) return
    const ok = await ejecutar(
      `getnet-lote:${sucursal}:${lote.referencia}:${Date.now()}`,
      `${BASE_GETNET}/${sucursal}/lotes`,
      {
        fecha_liquidacion: lote.fecha_liquidacion,
        origen: 'simulado',
        lineas: [{
          referencia: lote.referencia.trim(),
          tipo: lote.tipo,
          monto_clp: enteroPositivo(lote.monto_clp),
          comision_clp: enteroPositivo(lote.comision_clp, true),
          estado: lote.estado,
        }],
      },
      () => `Lote Getnet simulado importado (${lote.referencia.trim()}).`,
    )
    if (ok) {
      setLote((prev) => ({ ...prev, referencia: '', monto_clp: '', comision_clp: '0' }))
      cargarGetnet()
    }
  }

  async function decidir(ref, tipo, decision) {
    const motivo = motivoDecision.trim() || `Resolución ${decision} desde Gestión`
    const ok = await ejecutar(
      `getnet-dec:${ref}:${decision}:${Date.now()}`,
      `${BASE_GETNET}/transacciones/${encodeURIComponent(ref)}/decision`,
      { tipo: tipo || 'venta', decision, motivo },
      () => `Transacción ${ref} actualizada (${decision}).`,
    )
    if (ok) { setMotivoDecision(''); cargarGetnet() }
  }

  async function confirmarPago(ref) {
    const ok = await ejecutar(
      `getnet-conf:${ref}:${Date.now()}`,
      `${BASE_GETNET}/transacciones/${encodeURIComponent(ref)}/confirmar-pago`,
      {},
      () => `Pago pendiente ${ref} confirmado.`,
    )
    if (ok) cargarGetnet()
  }

  async function buscarDocs(e) {
    e.preventDefault()
    if (!cuentaId.trim()) return
    const r = await api(`${BASE_DOC}/cuentas/${encodeURIComponent(cuentaId.trim())}`).catch(() => null)
    if (r && r.estado === 200) setDocsCuenta(r.datos)
  }

  async function emitirDoc(e) {
    e.preventDefault()
    if (!pagoId.trim()) return
    const ok = await ejecutar(
      `doc-emitir:${pagoId.trim()}:${Date.now()}`,
      `${BASE_DOC}/pagos/${encodeURIComponent(pagoId.trim())}`,
      { modo: 'simulado', resultado_emisor: resultadoEmisor },
      (d) => `Documento simulado ${d.documento_id || ''} (${d.estado || 'registrado'}). Sin validez tributaria.`,
    )
    if (ok) {
      setPagoId('')
      if (cuentaId.trim()) {
        const r = await api(`${BASE_DOC}/cuentas/${encodeURIComponent(cuentaId.trim())}`).catch(() => null)
        if (r && r.estado === 200) setDocsCuenta(r.datos)
      }
    }
  }

  async function conciliarDoc(docId, resultado) {
    const ok = await ejecutar(
      `doc-conc:${docId}:${resultado}:${Date.now()}`,
      `${BASE_DOC}/${encodeURIComponent(docId)}/conciliacion`,
      { resultado },
      () => `Documento ${docId} conciliado como ${resultado}.`,
    )
    if (ok && cuentaId.trim()) {
      const r = await api(`${BASE_DOC}/cuentas/${encodeURIComponent(cuentaId.trim())}`).catch(() => null)
      if (r && r.estado === 200) setDocsCuenta(r.datos)
    }
  }

  const transacciones = estadoGetnet?.transacciones || estadoGetnet?.diferencias || []
  const documentos = docsCuenta?.documentos || []

  return (
    <div className="bloque">
      <div className="aviso" role="note">
        <strong>Modo simulación:</strong> Getnet (RF-041) y documentos de venta SII (RF-042) operan en simulación hasta
        completar las validaciones externas VT-01 y VT-03. Ningún documento tiene validez tributaria.
      </div>

      <section className="panel bloque">
        <h2>Conciliación Getnet simulada (RF-041 · SDD-02 / SDD-11)</h2>
        <div className="fila">
          <label className="fila">
            <input type="checkbox" checked={todas} onChange={(e) => setTodas(e.target.checked)} />
            Mostrar también resueltas
          </label>
          <label>Desde <input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
          <label>Hasta <input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
          <button onClick={cargarGetnet}>Actualizar</button>
        </div>

        {puedeOperar && (
          <form className="fila" onSubmit={importarLote}>
            <input type="date" value={lote.fecha_liquidacion} onChange={(e) => setLote({ ...lote, fecha_liquidacion: e.target.value })} />
            <input placeholder="Referencia Getnet" value={lote.referencia} onChange={(e) => setLote({ ...lote, referencia: e.target.value })} />
            <select value={lote.tipo} onChange={(e) => setLote({ ...lote, tipo: e.target.value })}>
              <option value="venta">Venta</option>
              <option value="reversa">Reversa</option>
            </select>
            <input placeholder="Monto CLP" value={lote.monto_clp} onChange={(e) => setLote({ ...lote, monto_clp: e.target.value })} />
            <input placeholder="Comisión CLP" value={lote.comision_clp} onChange={(e) => setLote({ ...lote, comision_clp: e.target.value })} />
            <select value={lote.estado} onChange={(e) => setLote({ ...lote, estado: e.target.value })}>
              <option value="aprobada">Aprobada</option>
              <option value="incierta">Incierta</option>
            </select>
            <button className="primario" type="submit" disabled={!lineaGetnetValida(lote)}>Importar lote simulado</button>
          </form>
        )}

        {puedeOperar && transacciones.length > 0 && (
          <input
            placeholder="Motivo para aceptar diferencia o rechazar"
            value={motivoDecision}
            onChange={(e) => setMotivoDecision(e.target.value)}
          />
        )}

        {transacciones.length === 0 ? <p className="chico">Sin transacciones o diferencias abiertas en esta sucursal.</p> : (
          <table className="tabla">
            <thead><tr><th>Referencia</th><th>Tipo</th><th>Monto / Comisión</th><th>Estado</th><th /></tr></thead>
            <tbody>
              {transacciones.map((t) => (
                <tr key={`${t.referencia}-${t.tipo || 'venta'}`}>
                  <td><strong>{t.referencia}</strong></td>
                  <td>{t.tipo || 'venta'}</td>
                  <td>{pesos(t.monto_clp)} {t.comision_clp ? `(com. ${pesos(t.comision_clp)})` : ''}</td>
                  <td>{t.estado}</td>
                  <td className="fila">
                    {puedeOperar && t.estado !== 'conciliada' && (
                      <>
                        <button onClick={() => decidir(t.referencia, t.tipo, 'aceptar_diferencia')}>Aceptar dif.</button>
                        <button onClick={() => decidir(t.referencia, t.tipo, 'rechazar')}>Rechazar</button>
                        {t.estado === 'incierta' && <button className="primario" onClick={() => confirmarPago(t.referencia)}>Confirmar</button>}
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}

        <h3>Pagos tarjeta sin liquidar ({sinLiquidar.length})</h3>
        {sinLiquidar.length === 0 ? <p className="chico">Sin pagos de tarjeta pendientes de liquidación en el rango.</p> : (
          <table className="tabla">
            <thead><tr><th>Pago</th><th>Referencia</th><th>Monto</th><th>Fecha</th></tr></thead>
            <tbody>
              {sinLiquidar.map((p) => (
                <tr key={p.id || p.pago_id}>
                  <td>{p.id || p.pago_id}</td>
                  <td>{p.referencia_externa || '—'}</td>
                  <td>{pesos(p.monto_clp)}</td>
                  <td className="chico">{p.creado_en ? fechaChile(p.creado_en) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel bloque">
        <h2>Documentos de venta simulados (RF-042 · SDD-02)</h2>
        {puedeOperar && (
          <form className="fila" onSubmit={emitirDoc}>
            <input placeholder="ID de pago (PAG-...)" value={pagoId} onChange={(e) => setPagoId(e.target.value)} />
            <select value={resultadoEmisor} onChange={(e) => setResultadoEmisor(e.target.value)}>
              <option value="emitido">Emisor simulado: emitido</option>
              <option value="incierto">Emisor simulado: incierto</option>
            </select>
            <button className="primario" type="submit" disabled={!pagoId.trim()}>Emitir documento simulado</button>
          </form>
        )}
        <form className="fila" onSubmit={buscarDocs}>
          <input placeholder="Consultar por ID de cuenta (CUE-...)" value={cuentaId} onChange={(e) => setCuentaId(e.target.value)} />
          <button type="submit" disabled={!cuentaId.trim()}>Buscar documentos</button>
        </form>
        {docsCuenta && (
          documentos.length === 0 ? <p className="chico">La cuenta no tiene documentos asociados.</p> : (
            <table className="tabla">
              <thead><tr><th>Documento</th><th>Pago</th><th>Modo / Estado</th><th>Folio</th><th /></tr></thead>
              <tbody>
                {documentos.map((d) => (
                  <tr key={d.id}>
                    <td>{d.id}</td>
                    <td className="chico">{d.pago_id}</td>
                    <td>{d.modo} · <strong>{d.estado}</strong></td>
                    <td>{d.folio || '—'}</td>
                    <td className="fila">
                      {puedeOperar && d.estado === 'incierto' && (
                        <>
                          <button className="primario" onClick={() => conciliarDoc(d.id, 'emitido')}>Confirmar emitido</button>
                          <button onClick={() => conciliarDoc(d.id, 'rechazado')}>Marcar rechazado</button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        )}
      </section>
    </div>
  )
}
