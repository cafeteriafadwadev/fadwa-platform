'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, accion, ApiCaida } from '../../lib/api.js'
import { pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'
import {
  DENOMINACIONES, cuerpoCierre, cuerpoMovimiento, montoEntero, nombreMedio, nombreMovimiento,
  problemasApertura, problemasCierre, problemasMovimiento, totalConteo, turnoSinConexion,
} from '../../lib/turno.js'

const BASE = '/cafeteria/caja'

// Pestaña «Turno» de la caja (Incremento 3, RF-040): apertura con fondo, movimientos,
// arqueo y cierre con cuadratura. Lo esperado y las diferencias los calcula el servicio.
// Sin internet (RF-062, ADR-0018) todo sigue: abrir, movimientos y cierre quedan guardados en el equipo y se
// envían al volver la conexión; mientras tanto se ve una estimación y el cuadre real lo hace el servicio al recibirlos.
export function Turno({ sucursal, roles, cola, enCola, refrescarCola }) {
  const [estado, setEstado] = useState(null)
  const [cerrado, setCerrado] = useState(null)
  const [aviso, setAviso] = useState({ tipo: '', texto: '' })
  const [sinRed, setSinRed] = useState(false)
  const opera = roles.includes('caja') || roles.includes('administracion')
  const memo = `fadwa-turno:${sucursal}`

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const r = await api(`${BASE}/${sucursal}/estado`)
      if (r.estado === 200) { setEstado(r.datos); setSinRed(false); window.localStorage.setItem(memo, JSON.stringify(r.datos)) }
      else setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    } catch (e) {
      if (!(e instanceof ApiCaida)) return
      setSinRed(true)
      const copia = JSON.parse(window.localStorage.getItem(memo) || 'null')
      setEstado(copia || { turno: null, denominaciones: DENOMINACIONES, dia_cerrado: false })
    }
  }, [sucursal, memo])

  useEffect(() => { cargar() }, [cargar])
  // Cuando lo guardado termina de enviarse, se vuelve a pedir el estado real.
  const pendientes = enCola ? enCola.pendientes.length : 0
  useEffect(() => {
    if (pendientes > 0) return
    cargar()
    setAviso((a) => (a.texto.includes('guardado') ? { tipo: '', texto: '' } : a))
  }, [pendientes, cargar])

  /** Envía un comando idempotente; recarga y devuelve los datos si el servicio lo aceptó.
   *  guardar(clave): si no hay conexión, guarda la acción en el equipo con la misma clave (no se duplica). */
  async function ejecutar(intencion, ruta, cuerpo, exito, guardar) {
    let r
    try {
      r = await accion(intencion, ruta, cuerpo)
    } catch (e) {
      if (guardar && cola && e instanceof ApiCaida) {
        guardar(e.clave)
        refrescarCola()
        setSinRed(true)
        setAviso({ tipo: 'ok', texto: `${exito.replace(/\.$/, '')} sin conexión: quedó guardado en este equipo y se enviará al volver internet.` })
        return { guardado: true }
      }
      setAviso({ tipo: 'error', texto: 'Sin conexión: no se registró. Reintenta; no se duplicará.' })
      return null
    }
    await cargar()
    if (r.estado === 200) {
      setAviso({ tipo: 'ok', texto: exito })
      return r.datos
    }
    setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    return null
  }

  if (!estado) return aviso.texto ? <div className={`aviso ${aviso.tipo}`} role="alert">{aviso.texto}</div> : <p className="chico">Cargando…</p>
  const guardado = enCola ? enCola.pendientes : []
  const turno = turnoSinConexion(estado.turno, guardado, sucursal)
  // Turno a usar en lo que se guarde: el del servicio o la referencia local del abierto sin conexión.
  const ref = turno && turno.turno_id

  /** Con turno abierto sin conexión (o con algo ya guardado antes), se guarda directo para respetar el orden. */
  function guardarOEnviar(intencion, ruta, cuerpo, exito, tipo) {
    const guardar = (clave) => cola.encolar(tipo, ref, cuerpo, clave)
    if (turno.local || guardado.length) {
      guardar(undefined)
      refrescarCola()
      setAviso({ tipo: 'ok', texto: `${exito.replace(/\.$/, '')}: quedó guardado en este equipo y se enviará en orden al volver internet.` })
      return Promise.resolve({ guardado: true })
    }
    return ejecutar(intencion, ruta, cuerpo, exito, guardar)
  }

  return (
    <div className="bloque">
      {aviso.texto && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
      {sinRed && <p className="chico alerta">Sin conexión: puedes seguir trabajando. Lo que hagas queda guardado en este equipo y el sistema lo cuadra al volver internet.</p>}
      {turno && turno.estimado && <p className="chico alerta">Montos estimados con lo guardado sin conexión; el sistema los confirma al recibirlo.</p>}
      {cerrado && <ResultadoCierre turno={cerrado} />}
      {!turno && estado.dia_cerrado && <p className="chico">El día de hoy está cerrado. Para abrir otro turno, Gerencia debe reabrirlo.</p>}
      {!turno && opera && !estado.dia_cerrado && (
        <Apertura estado={estado} onAbrir={async (cuerpo) => {
          const d = await ejecutar(`turno:abrir:${sucursal}:${JSON.stringify(cuerpo)}`, `${BASE}/${sucursal}/turnos`, cuerpo, 'Caja abierta.',
            (clave) => cola.encolar('turno_abrir', cola.nuevoTurnoLocal(), cuerpo, clave, { sucursal }))
          if (d) setCerrado(null)
        }} />
      )}
      {!turno && !opera && <p className="chico">No hay un turno abierto en esta sucursal.</p>}
      {turno && (
        <div className="columnas">
          <Resumen turno={turno} />
          <section className="bloque">
            {opera && <Movimiento turno={turno} onRegistrar={(cuerpo) => guardarOEnviar(`turno:mov:${ref}:${JSON.stringify(cuerpo)}`,
              `${BASE}/turnos/${ref}/movimientos`, cuerpo, `${nombreMovimiento(cuerpo.tipo)} registrado.`, 'movimiento')} />}
            {opera && <Cierre turno={turno} denominaciones={estado.denominaciones || DENOMINACIONES} onCerrar={async (cuerpo) => {
              const d = await guardarOEnviar(`turno:cierre:${ref}:${JSON.stringify(cuerpo)}`, `${BASE}/turnos/${ref}/cierre`,
                cuerpo, 'Turno cerrado.', 'turno_cierre')
              if (d && !d.guardado) setCerrado(d)
              return !!d
            }} />}
          </section>
        </div>
      )}
      <ResumenDia sucursal={sucursal} turnoId={turno && turno.turno_id} cerrado={cerrado} roles={roles} ejecutar={ejecutar} />
    </div>
  )
}

function Problemas({ lista }) {
  if (!lista.length) return null
  return <ul className="chico alerta" style={{ margin: 0 }}>{lista.map((p) => <li key={p}>{p}</li>)}</ul>
}

function Apertura({ estado, onAbrir }) {
  const entrega = estado.entrega_pendiente
  const [fondo, setFondo] = useState(entrega ? String(entrega.monto_clp) : '')
  const [nota, setNota] = useState('')
  const [enviado, setEnviado] = useState(false)
  const problemas = problemasApertura({ fondo, nota }, entrega)
  return (
    <form className="panel bloque" onSubmit={(e) => {
      e.preventDefault()
      setEnviado(true)
      if (problemas.length === 0) onAbrir({ fondo_inicial_clp: montoEntero(fondo), ...(nota.trim() ? { nota: nota.trim() } : {}) })
    }}>
      <h2>Abrir caja</h2>
      {entrega && <p>El turno anterior entregó <strong>{pesos(entrega.monto_clp)}</strong>. Cuéntalos y escribe lo que recibes.</p>}
      {estado.cobros_sin_turno && estado.cobros_sin_turno.cantidad > 0 && (
        <p className="alerta chico">Hay {estado.cobros_sin_turno.cantidad} cobro(s) por {pesos(estado.cobros_sin_turno.monto_clp)} registrados con la caja cerrada: entran a este turno.</p>
      )}
      <div className="campos">
        <label>Fondo inicial (pesos)
          <input inputMode="numeric" value={fondo} onChange={(e) => setFondo(e.target.value)} required />
        </label>
        <label style={{ gridColumn: 'span 2' }}>Nota (obligatoria si no cuadra con lo entregado)
          <input value={nota} onChange={(e) => setNota(e.target.value)} maxLength={500} />
        </label>
      </div>
      {enviado && <Problemas lista={problemas} />}
      <button className="primario">Abrir turno</button>
    </form>
  )
}

function Resumen({ turno }) {
  const t = turno.totales
  return (
    <section className="panel">
      <h2>Turno abierto</h2>
      <p className="chico">Abierto por {turno.abierto_por} · {new Date(turno.abierto_en).toLocaleString('es-CL')} · fecha {turno.fecha_negocio}</p>
      <table className="tabla">
        <tbody>
          <tr><td>Fondo inicial</td><td>{pesos(turno.fondo_inicial_clp)}</td></tr>
          {Object.entries(t.por_medio_clp).map(([m, v]) => <tr key={m}><td>Ventas en {nombreMedio(m).toLowerCase()}</td><td>{pesos(v)}</td></tr>)}
          <tr><td>Ingresos</td><td>{pesos(t.ingresos_clp)}</td></tr>
          <tr><td>Egresos</td><td>{pesos(-t.egresos_clp)}</td></tr>
          <tr><td>Retiros</td><td>{pesos(-t.retiros_clp)}</td></tr>
          <tr><th>Efectivo que debería haber</th><th className="total">{pesos(t.efectivo_esperado_clp)}</th></tr>
        </tbody>
      </table>
      {t.recibido_sin_turno_clp !== 0 && <p className="chico">Incluye {pesos(t.recibido_sin_turno_clp)} cobrados con la caja cerrada.</p>}
      <h3 style={{ marginTop: '1rem' }}>Movimientos</h3>
      {turno.movimientos.length === 0 && <p className="chico">Todavía no hay movimientos.</p>}
      <ul className="lista">
        {turno.movimientos.map((m) => (
          <li key={m.movimiento_id}>
            <span>{nombreMovimiento(m.tipo)} · {nombreMedio(m.medio)}{m.motivo ? ` · ${m.motivo}` : ''}{m.custodio_receptor ? ` · recibe ${m.custodio_receptor}` : ''}
              <span className="chico"> {new Date(m.registrado_en).toLocaleTimeString('es-CL')} · {m.actor}</span></span>
            <span>{pesos(m.monto_clp)}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

function Movimiento({ turno, onRegistrar }) {
  const vacio = { tipo: 'retiro', monto: '', motivo: '', respaldo: '', receptor: '' }
  const [f, setF] = useState(vacio)
  const [enviado, setEnviado] = useState(false)
  const problemas = problemasMovimiento(f)
  const campo = (k) => ({ value: f[k], onChange: (e) => setF({ ...f, [k]: e.target.value }) })
  return (
    <form className="panel bloque" onSubmit={async (e) => {
      e.preventDefault()
      setEnviado(true)
      if (problemas.length) return
      if (await onRegistrar(cuerpoMovimiento(f))) { setF(vacio); setEnviado(false) }
    }}>
      <h2>Movimiento de efectivo</h2>
      <div className="campos">
        <label>Tipo
          <select {...campo('tipo')}>
            <option value="retiro">Retiro (sale para depósito o custodia)</option>
            <option value="egreso">Egreso (gasto pagado con la caja)</option>
            <option value="ingreso">Ingreso (sencillo o aporte)</option>
          </select>
        </label>
        <label>Monto (pesos)<input inputMode="numeric" {...campo('monto')} /></label>
        <label>Motivo<input maxLength={500} {...campo('motivo')} /></label>
        <label>Respaldo (boleta, sobre, vale)<input maxLength={120} {...campo('respaldo')} /></label>
        {f.tipo === 'retiro' && <label>Quién recibe el efectivo<input maxLength={120} {...campo('receptor')} /></label>}
      </div>
      <p className="chico">En caja debería haber {pesos(turno.totales.efectivo_esperado_clp)}.</p>
      {enviado && <Problemas lista={problemas} />}
      <button className="primario">Registrar</button>
    </form>
  )
}

function Cierre({ turno, denominaciones, onCerrar }) {
  const vacio = { conteo: {}, tarjeta: '', transferencia: '', justificacion: '', retiro: '', receptor: '', respaldo: '' }
  const [f, setF] = useState(vacio)
  const [enviado, setEnviado] = useState(false)
  const t = turno.totales
  const esperado = t.efectivo_esperado_clp
  const problemas = problemasCierre(f, esperado, t.por_medio_clp)
  const contado = totalConteo(f.conteo)
  const campo = (k) => ({ value: f[k], onChange: (e) => setF({ ...f, [k]: e.target.value }) })
  return (
    <form className="panel bloque" onSubmit={async (e) => {
      e.preventDefault()
      setEnviado(true)
      if (problemas.length) return
      if (await onCerrar(cuerpoCierre(f))) { setF(vacio); setEnviado(false) }
    }}>
      <h2>Arqueo y cierre</h2>
      <p className="chico">Cuenta billetes y monedas. Escribe 0 donde no haya.</p>
      <div className="campos">
        {denominaciones.map((d) => (
          <label key={d}>{pesos(d)}
            <input inputMode="numeric" value={f.conteo[d] ?? ''} onChange={(e) => setF({ ...f, conteo: { ...f.conteo, [d]: e.target.value } })} />
          </label>
        ))}
      </div>
      <p>Contado: <strong>{contado === null ? 'revisa las cantidades' : pesos(contado)}</strong> · Debería haber: <strong>{pesos(esperado)}</strong>
        {contado !== null && contado !== esperado && <span className="alerta"> · Diferencia {pesos(contado - esperado)}</span>}</p>
      <div className="campos">
        <label>Tarjeta según Getnet (sistema {pesos(t.por_medio_clp.tarjeta)})<input inputMode="numeric" placeholder="vacío = igual al sistema" {...campo('tarjeta')} /></label>
        <label>Transferencias verificadas (sistema {pesos(t.por_medio_clp.transferencia)})<input inputMode="numeric" placeholder="vacío = igual al sistema" {...campo('transferencia')} /></label>
        <label style={{ gridColumn: 'span 2' }}>Justificación de diferencias<input maxLength={1000} {...campo('justificacion')} /></label>
        <label>Retiro al cierre (pesos)<input inputMode="numeric" {...campo('retiro')} /></label>
        <label>Quién recibe el retiro<input maxLength={120} {...campo('receptor')} /></label>
        <label>Respaldo del retiro<input maxLength={120} {...campo('respaldo')} /></label>
      </div>
      {enviado && <Problemas lista={problemas} />}
      <button className="primario">Cerrar turno</button>
    </form>
  )
}

function ResultadoCierre({ turno }) {
  const q = turno.cuadratura
  return (
    <section className="panel">
      <h2>Turno cerrado</h2>
      <table className="tabla">
        <thead><tr><th>Medio</th><th>Sistema</th><th>Contado o declarado</th><th>Diferencia</th></tr></thead>
        <tbody>
          {['efectivo', 'tarjeta', 'transferencia'].map((m) => (
            <tr key={m}><td>{nombreMedio(m)}{q.sin_declarar.includes(m) ? ' (no declarado)' : ''}</td><td>{pesos(q[m].sistema_clp)}</td>
              <td>{pesos(q[m].declarado_clp)}</td><td className={q[m].diferencia_clp ? 'alerta' : ''}>{pesos(q[m].diferencia_clp)}</td></tr>
          ))}
        </tbody>
      </table>
      {turno.requiere_revision && <p className="alerta">Quedó para revisión de Administración.</p>}
      <p>Pasa al turno siguiente: <strong>{pesos(turno.entrega_siguiente_clp)}</strong></p>
    </section>
  )
}

const minimoTexto = 10

// Resumen del día con su cierre definitivo: Administración cierra (todos los turnos cerrados), Gerencia reabre con motivo.
function ResumenDia({ sucursal, turnoId, cerrado, roles, ejecutar }) {
  const [dia, setDia] = useState(null)
  const [version, setVersion] = useState(0)
  const [texto, setTexto] = useState('')
  const cierra = roles.includes('administracion')
  const reabre = roles.includes('gerencia')
  useEffect(() => {
    if (!sucursal) return
    api(`${BASE}/${sucursal}/dia`).then((r) => setDia(r.estado === 200 ? r.datos : null)).catch(() => {})
  }, [sucursal, turnoId, cerrado, version])
  if (!dia) return null
  const estadoDia = dia.cierre ? dia.cierre.estado : 'abierto'
  const diaCerrado = estadoDia === 'cerrado'

  async function cerrarDia() {
    const cuerpo = { fecha: dia.fecha, ...(texto.trim() ? { observacion: texto.trim() } : {}) }
    const d = await ejecutar(`dia:cierre:${sucursal}:${dia.fecha}:${dia.cierre ? dia.cierre.version : 0}`, `${BASE}/${sucursal}/dia/cierre`,
      cuerpo, 'Día cerrado. Para abrir otro turno hoy, Gerencia debe reabrirlo.')
    if (d) { setTexto(''); setVersion((v) => v + 1) }
  }

  async function reabrirDia() {
    const d = await ejecutar(`dia:reapertura:${sucursal}:${dia.fecha}:${dia.cierre.version}`, `${BASE}/${sucursal}/dia/reapertura`,
      { fecha: dia.fecha, motivo: texto.trim() }, 'Día reabierto. El cierre anterior queda en el historial.')
    if (d) { setTexto(''); setVersion((v) => v + 1) }
  }

  return (
    <section className="panel">
      <h2>Resumen del día {dia.fecha} · {diaCerrado ? 'día cerrado' : estadoDia === 'reabierto' ? 'reabierto' : 'abierto'}</h2>
      <table className="tabla">
        <thead><tr><th>Turno</th><th>Estado</th><th>Ventas</th><th>Diferencia efectivo</th></tr></thead>
        <tbody>
          {dia.turnos.map((t) => (
            <tr key={t.turno_id}><td>{t.abierto_por} · {new Date(t.abierto_en).toLocaleTimeString('es-CL')}</td>
              <td>{t.estado}{t.requiere_revision ? ' · en revisión' : ''}</td><td>{pesos(t.totales.total_ventas_clp)}</td>
              <td className={t.diferencia_clp ? 'alerta' : ''}>{t.diferencia_clp === null ? '—' : pesos(t.diferencia_clp)}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="chico">Ventas del día {pesos(dia.total_ventas_clp)} · Cuentas con saldo pendiente: {dia.saldos_pendientes.cuentas} ({pesos(dia.saldos_pendientes.monto_clp)})
        {dia.cobros_sin_turno.cantidad > 0 && ` · Cobros sin turno: ${pesos(dia.cobros_sin_turno.monto_clp)}`}</p>
      {!diaCerrado && cierra && (
        <div className="bloque">
          <p className="chico">El cierre del día deja fijos los totales. Necesita todos los turnos cerrados; si quedan pendientes, explícalos.</p>
          <label>Observación (opcional si no hay pendientes)
            <textarea rows={2} value={texto} onChange={(e) => setTexto(e.target.value)} maxLength={1000} />
          </label>
          <div><button className="primario" disabled={dia.turnos_abiertos > 0} onClick={cerrarDia}>Cerrar el día</button>
            {dia.turnos_abiertos > 0 && <span className="chico"> Primero cierra el turno abierto.</span>}</div>
        </div>
      )}
      {diaCerrado && reabre && (
        <div className="bloque">
          <label>Motivo para reabrir (mínimo {minimoTexto} caracteres)
            <textarea rows={2} value={texto} onChange={(e) => setTexto(e.target.value)} maxLength={1000} />
          </label>
          <div><button disabled={texto.trim().length < minimoTexto} onClick={reabrirDia}>Reabrir el día</button></div>
        </div>
      )}
      {dia.historial_cierre && dia.historial_cierre.length > 0 && (
        <ul className="lista chico">
          {dia.historial_cierre.map((h) => (
            <li key={h.version}>{h.tipo === 'cierre' ? 'Cerrado' : 'Reabierto'} por {h.por} · {new Date(h.en).toLocaleString('es-CL')}
              {h.tipo === 'cierre' && ` · ventas ${pesos(Number(h.total_ventas_clp))}`}{h.motivo ? ` · ${h.motivo}` : ''}</li>
          ))}
        </ul>
      )}
    </section>
  )
}
