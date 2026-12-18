'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, accion } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { fechaChile, pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'
import { aplicacionesValidas, conciliacionValida, montoEnteroPositivo } from '../../lib/efectivo.js'

const BASE = '/cafeteria/custodia'
const BANCO_DEPOSITO = 'Banco Santander'
const ESTADO = { por_recoger: 'Por recoger', en_custodia: 'En custodia', depositado: 'Depositado' }
const ESTADO_CONC = { pendiente: 'Pendiente', conciliado: 'Conciliado', excepcion: 'Excepción' }

// Efectivo retirado de las cajas (Incremento 3, D-12, SDD-11): el encargado de compras recoge cada retiro,
// confirma lo que recibió y lo deposita con su comprobante. Finanzas, gerencia y auditoría ven la conciliación.
export default function Efectivo() {
  const { ambito, sucursal, setSucursal, error: errorAmbito, salir } = useAmbito()
  const [datos, setDatos] = useState(null)
  const [aviso, setAviso] = useState({ tipo: '', texto: '' })
  const custodia = !!ambito && ['compras', 'administracion'].some((r) => ambito.roles.includes(r))
  const concilia = !!ambito && ['finanzas', 'gerencia'].some((r) => ambito.roles.includes(r))

  const cargar = useCallback(async () => {
    try {
      const r = await api(BASE)
      if (r.estado === 200) setDatos(r.datos)
      else setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    } catch {
      setAviso({ tipo: 'error', texto: 'Sin conexión con el sistema.' })
    }
  }, [])

  useEffect(() => { if (ambito) cargar() }, [ambito, cargar])

  async function ejecutar(intencion, ruta, cuerpo, exito) {
    let r
    try {
      r = await accion(intencion, ruta, cuerpo)
    } catch {
      setAviso({ tipo: 'error', texto: 'Sin conexión: no se registró. Reintenta; no se duplicará.' })
      return false
    }
    await cargar()
    if (r.estado === 200) { setAviso({ tipo: 'ok', texto: exito }); return true }
    setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    return false
  }

  return (
    <>
      <Barra titulo="Efectivo" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir} />
      <main className="pagina">
        {errorAmbito && <div className="aviso error" role="alert">{errorAmbito}</div>}
        {aviso.texto && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
        {!datos && !aviso.texto && <p className="chico">Cargando…</p>}
        {datos && (
          <div className="bloque">
            <section className="panel">
              <h2>Resumen</h2>
              <p>Por recoger <strong>{pesos(datos.totales.por_recoger_clp)}</strong> · En custodia <strong>{pesos(datos.totales.en_custodia_clp)}</strong>
                {' '}· Depositado <strong>{pesos(datos.totales.depositado_clp)}</strong>
                {datos.totales.diferencias_recepcion_clp !== 0 && <span className="alerta"> · Diferencias al recibir {pesos(datos.totales.diferencias_recepcion_clp)}</span>}</p>
            </section>
            <Retiros retiros={datos.retiros} custodia={custodia} ejecutar={ejecutar} />
            {custodia && <NuevoDeposito retiros={datos.retiros.filter((r) => r.estado === 'en_custodia')} ejecutar={ejecutar} />}
            <Depositos depositos={datos.depositos} concilia={concilia} ejecutar={ejecutar} />
          </div>
        )}
      </main>
    </>
  )
}

function Retiros({ retiros, custodia, ejecutar }) {
  const [recibiendo, setRecibiendo] = useState(null)
  const [monto, setMonto] = useState('')
  const [nota, setNota] = useState('')
  const intento = useRef(crypto.randomUUID())

  async function confirmar(r) {
    const recibido = montoEnteroPositivo(monto, true)
    const ok = await ejecutar(`recepcion:${r.movimiento_id}:${intento.current}`, `${BASE}/retiros/${r.movimiento_id}/recepcion`,
      { monto_recibido_clp: recibido, ...(nota.trim() ? { nota: nota.trim() } : {}) }, 'Recepción registrada.')
    if (ok) { setRecibiendo(null); setMonto(''); setNota(''); intento.current = crypto.randomUUID() }
  }

  return (
    <section className="panel">
      <h2>Retiros de caja</h2>
      {retiros.length === 0 && <p className="chico">No hay retiros.</p>}
      {retiros.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Retiro</th><th>Monto</th><th>Estado</th><th>Recibido / depositado</th><th /></tr></thead>
          <tbody>
            {retiros.map((r) => (
              <tr key={r.movimiento_id}>
                <td>{fechaChile(r.retirado_en)} · {r.sucursal_id}<div className="chico">por {r.retirado_por} · entrega a {r.entregado_a}
                  {r.aviso && ` · aviso a compras: ${r.aviso === 'leido' ? 'leído' : 'sin leer'}`}</div></td>
                <td>{pesos(r.retirado_clp)}</td>
                <td>{ESTADO[r.estado]}</td>
                <td>{r.recibido_clp === null ? '—' : `${pesos(r.recibido_clp)} / ${pesos(r.depositado_clp)}`}
                  {r.diferencia_recepcion_clp ? <div className="chico alerta">diferencia {pesos(r.diferencia_recepcion_clp)}: {r.nota_recepcion}</div> : null}</td>
                <td>
                  {custodia && r.estado === 'por_recoger' && recibiendo !== r.movimiento_id &&
                    <button onClick={() => { setRecibiendo(r.movimiento_id); setMonto(String(r.retirado_clp)); setNota('') }}>Recibí el efectivo</button>}
                  {recibiendo === r.movimiento_id && (
                    <div className="bloque">
                      <label>Monto recibido<input inputMode="numeric" value={monto} onChange={(e) => setMonto(e.target.value)} /></label>
                      {montoEnteroPositivo(monto, true) !== null && montoEnteroPositivo(monto, true) !== r.retirado_clp &&
                        <label>¿Por qué no cuadra? (mínimo 10 caracteres)<input value={nota} onChange={(e) => setNota(e.target.value)} /></label>}
                      <div className="fila">
                        <button className="primario" disabled={montoEnteroPositivo(monto, true) === null ||
                          (montoEnteroPositivo(monto, true) !== r.retirado_clp && nota.trim().length < 10)} onClick={() => confirmar(r)}>Confirmar</button>
                        <button onClick={() => setRecibiendo(null)}>Cancelar</button>
                      </div>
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

function NuevoDeposito({ retiros, ejecutar }) {
  const hoy = new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Santiago' })
  // El efectivo siempre se deposita en Banco Santander, cuenta de Cafetería Fadwa (Gerencia, 2026-12-10).
  const [f, setF] = useState({ fecha: hoy, banco: BANCO_DEPOSITO, comprobante: '', nota: '' })
  const [montos, setMontos] = useState({})
  const intento = useRef(crypto.randomUUID())
  if (retiros.length === 0) return null
  const aplicaciones = retiros.filter((r) => String(montos[r.movimiento_id] || '').trim() !== '')
    .map((r) => ({ movimiento_id: r.movimiento_id, monto_clp: montoEnteroPositivo(montos[r.movimiento_id]), maximo: r.en_custodia_clp }))
  const valido = f.banco.trim().length >= 2 && f.comprobante.trim().length >= 3 && aplicacionesValidas(aplicaciones)
  const total = aplicaciones.reduce((s, a) => s + (a.monto_clp || 0), 0)
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.value }))

  async function registrar() {
    const ok = await ejecutar(`deposito:${intento.current}`, `${BASE}/depositos`,
      { fecha: f.fecha, banco: f.banco.trim(), comprobante: f.comprobante.trim(), ...(f.nota.trim() ? { nota: f.nota.trim() } : {}),
        aplicaciones: aplicaciones.map(({ movimiento_id, monto_clp }) => ({ movimiento_id, monto_clp })) },
      `Depósito por ${pesos(total)} registrado.`)
    if (ok) { setF({ fecha: hoy, banco: BANCO_DEPOSITO, comprobante: '', nota: '' }); setMontos({}); intento.current = crypto.randomUUID() }
  }

  return (
    <section className="panel bloque">
      <h2>Registrar depósito</h2>
      <div className="campos">
        <label>Fecha<input type="date" value={f.fecha} max={hoy} onChange={set('fecha')} /></label>
        <label>Banco<input value={f.banco} onChange={set('banco')} /></label>
        <label>N° de comprobante<input value={f.comprobante} onChange={set('comprobante')} /></label>
      </div>
      <table className="tabla">
        <thead><tr><th>Retiro</th><th>En custodia</th><th>Monto que deposito</th></tr></thead>
        <tbody>
          {retiros.map((r) => (
            <tr key={r.movimiento_id}>
              <td>{fechaChile(r.retirado_en)} · {r.sucursal_id}</td>
              <td>{pesos(r.en_custodia_clp)}</td>
              <td><input inputMode="numeric" aria-label={`Monto del retiro ${r.movimiento_id}`} value={montos[r.movimiento_id] || ''}
                onChange={(e) => setMontos((m) => ({ ...m, [r.movimiento_id]: e.target.value }))} style={{ maxWidth: 120 }} />
                <button onClick={() => setMontos((m) => ({ ...m, [r.movimiento_id]: String(r.en_custodia_clp) }))}>Todo</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>Total del depósito: <strong>{pesos(total)}</strong></p>
      <div><button className="primario" disabled={!valido} onClick={registrar}>Registrar depósito</button></div>
    </section>
  )
}

function Depositos({ depositos, concilia, ejecutar }) {
  const [abierto, setAbierto] = useState(null)
  const [montoBanco, setMontoBanco] = useState('')
  const [refBanco, setRefBanco] = useState('')
  const [nota, setNota] = useState('')
  const intento = useRef(crypto.randomUUID())

  if (!depositos.length) return null

  async function confirmarConciliacion(d) {
    const monto = montoEnteroPositivo(montoBanco, true)
    const ok = await ejecutar(
      `conciliar:${d.deposito_id}:${intento.current}`,
      `${BASE}/depositos/${d.deposito_id}/conciliar`,
      { monto_banco_clp: monto, referencia_bancaria: refBanco.trim(), ...(nota.trim() ? { nota: nota.trim() } : {}) },
      'Conciliación bancaria registrada.',
    )
    if (ok) { setAbierto(null); setMontoBanco(''); setRefBanco(''); setNota(''); intento.current = crypto.randomUUID() }
  }

  return (
    <section className="panel">
      <h2>Depósitos y conciliación bancaria (SDD-11)</h2>
      <table className="tabla">
        <thead><tr><th>Fecha</th><th>Banco y comprobante</th><th>Monto</th><th>Registró</th><th>Conciliación</th><th /></tr></thead>
        <tbody>
          {depositos.map((d) => {
            const est = d.conciliacion_estado || 'pendiente'
            const monto = montoEnteroPositivo(montoBanco, true)
            return (
              <tr key={d.deposito_id}>
                <td>{d.fecha}</td>
                <td>{d.banco} · {d.comprobante}</td>
                <td>{pesos(d.monto_clp)}</td>
                <td>{d.registrado_por}</td>
                <td>
                  <span className={est === 'excepcion' ? 'alerta' : ''}>{ESTADO_CONC[est] || est}</span>
                  {d.referencia_bancaria && <div className="chico">ref. {d.referencia_bancaria} · banco {pesos(d.monto_banco_clp)}</div>}
                  {d.diferencia_banco_clp ? <div className="chico alerta">diferencia {pesos(d.diferencia_banco_clp)}: {d.nota_conciliacion}</div> : null}
                </td>
                <td>
                  {concilia && est === 'pendiente' && abierto !== d.deposito_id && (
                    <button onClick={() => { setAbierto(d.deposito_id); setMontoBanco(String(d.monto_clp)); setRefBanco(''); setNota('') }}>
                      Conciliar
                    </button>
                  )}
                  {abierto === d.deposito_id && (
                    <div className="bloque">
                      <label>Monto en cartola<input inputMode="numeric" value={montoBanco} onChange={(e) => setMontoBanco(e.target.value)} /></label>
                      <label>Referencia bancaria<input value={refBanco} placeholder="CARTOLA-..." onChange={(e) => setRefBanco(e.target.value)} /></label>
                      {monto !== null && monto !== d.monto_clp && (
                        <label>Motivo de diferencia (mínimo 10 caracteres)<input value={nota} onChange={(e) => setNota(e.target.value)} /></label>
                      )}
                      <div className="fila">
                        <button className="primario" disabled={!conciliacionValida(d.monto_clp, montoBanco, refBanco, nota)}
                          onClick={() => confirmarConciliacion(d)}>Confirmar</button>
                        <button onClick={() => setAbierto(null)}>Cancelar</button>
                      </div>
                    </div>
                  )}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </section>
  )
}
