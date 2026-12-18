'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, accion, ApiCaida } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { agregar, aItems, porEstacion, quitar, totalReferencia } from '../../lib/carrito.js'
import { nombreEstacion, nombreEstado, pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'
import { ColaSinConexion, NOMBRE_ACCION, esLocal, estimarCuenta } from '../../lib/cola.js'
import { Turno } from './turno.js'
import { AVISO_COMPROBANTE, lineasComprobante, pagosComprobante, puedeImprimir } from '../../lib/comprobante.js'

// Caja: pestaña Venta (mesas, cuenta abierta, carta, envío a cocina y cobro) y pestaña Turno
// (apertura, movimientos, arqueo y cierre, Incremento 3).
// Todos los montos los calcula el servicio; aquí solo se muestran.
export default function Caja() {
  const { ambito, sucursal, setSucursal, error: errorAmbito, salir } = useAmbito()
  const [mesas, setMesas] = useState([])
  const [carta, setCarta] = useState([])
  const [abiertas, setAbiertas] = useState([])
  const [cuentaId, setCuentaId] = useState('')
  const [detalle, setDetalle] = useState(null)
  const [carrito, setCarrito] = useState([])
  const [aviso, setAviso] = useState(null)
  const [mesaQr, setMesaQr] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const [sinRed, setSinRed] = useState(false)
  const [cola, setCola] = useState(null)
  const [enCola, setEnCola] = useState({ pendientes: [], conflictos: [] })
  const [pestana, setPestana] = useState('venta')
  const sincronizando = useRef(false)

  // Cola local por usuario y sucursal (RF-062, ADR-0018). Guarda las acciones de caja hechas sin internet; nunca claves de acceso.
  useEffect(() => {
    if (!ambito || !sucursal || typeof window === 'undefined') return
    setCola(new ColaSinConexion(window.localStorage, `fadwa-cola:${ambito.usuario}:${sucursal}`))
  }, [ambito, sucursal])

  // La pantalla de caja queda guardada en el equipo para abrir aunque se recargue sin internet (public/sw.js).
  useEffect(() => {
    if (typeof navigator !== 'undefined' && 'serviceWorker' in navigator) {
      navigator.serviceWorker.register('/sw.js', { scope: '/', updateViaCache: 'none' }).catch(() => {})
    }
  }, [])

  const refrescarCola = useCallback(() => {
    if (cola) setEnCola({ pendientes: cola.pendientes(), conflictos: cola.conflictos() })
  }, [cola])

  const cargarSucursal = useCallback(async () => {
    if (!sucursal) return
    const memo = `fadwa-copia:${sucursal}`
    try {
      const [m, c, a] = await Promise.all([
        api(`/cafeteria/sucursales/${sucursal}/mesas`),
        api(`/cafeteria/sucursales/${sucursal}/carta`),
        api(`/cafeteria/sucursales/${sucursal}/cuentas-abiertas`),
      ])
      if (m.estado === 200) setMesas(m.datos)
      if (c.estado === 200) setCarta(c.datos)
      if (a.estado === 200) setAbiertas(a.datos)
      if (m.estado === 200 && c.estado === 200) window.localStorage.setItem(memo, JSON.stringify({ mesas: m.datos, carta: c.datos }))
      setSinRed(false)
    } catch (e) {
      if (!(e instanceof ApiCaida)) throw e
      setSinRed(true)
      // Sin red: última carta y mesas conocidas, para seguir tomando pedidos.
      const copia = JSON.parse(window.localStorage.getItem(memo) || 'null')
      if (copia) {
        setMesas((x) => (x.length ? x : copia.mesas))
        setCarta((x) => (x.length ? x : copia.carta))
      }
    }
  }, [sucursal])

  const cargarCuenta = useCallback(async (id) => {
    if (!id || esLocal(id)) return setDetalle(id ? detalleLocal(id) : null)
    const memo = `fadwa-cuenta:${id}`
    try {
      const r = await api(`/cafeteria/cuentas/${id}/detalle`)
      if (r.estado === 200) { setDetalle(r.datos); window.localStorage.setItem(memo, JSON.stringify(r.datos)) }
      else setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    } catch {
      setSinRed(true)
      // Sin red: lo último que dijo el servicio de esta cuenta (ADR-0018).
      const copia = JSON.parse(window.localStorage.getItem(memo) || 'null')
      if (copia) setDetalle(copia)
    }
  }, [])

  const sincronizar = useCallback(async () => {
    if (!cola || cola.pendientes().length === 0 || sincronizando.current) return
    sincronizando.current = true // una sola sincronización a la vez en esta pestaña
    let r
    try {
      r = await cola.sincronizar((ruta, cuerpo, clave, ocurrido) => api(ruta, { metodo: 'POST', cuerpo, clave, ocurrido }))
    } finally {
      sincronizando.current = false
    }
    refrescarCola()
    if (r.requiereIngreso) setAviso({ tipo: 'error', texto: 'Tu sesión venció: vuelve a ingresar para enviar lo guardado en este equipo. No se pierde nada.' })
    if (r.enviados) {
      setSinRed(r.pendientes > 0)
      setAviso({ tipo: r.conflictos ? 'error' : 'ok', texto: `Se enviaron ${r.enviados} acciones guardadas sin conexión.${r.conflictos ? ' Revisa los conflictos.' : ''}` })
      if (esLocal(cuentaId) && r.mapa[cuentaId]) setCuentaId(r.mapa[cuentaId])
      await cargarSucursal().catch(() => {})
    }
  }, [cola, refrescarCola, cargarSucursal, cuentaId])

  useEffect(() => { cargarSucursal().catch(() => setAviso({ tipo: 'error', texto: 'Error inesperado.' })) }, [cargarSucursal])
  useEffect(() => { cargarCuenta(cuentaId) }, [cuentaId, cargarCuenta])
  useEffect(() => {
    refrescarCola()
    sincronizar().catch(() => {}) // al abrir la pantalla, enviar lo que quedó guardado
    const t = setInterval(() => { sincronizar().catch(() => {}) }, 10000)
    window.addEventListener('online', sincronizar)
    return () => { clearInterval(t); window.removeEventListener('online', sincronizar) }
  }, [refrescarCola, sincronizar])

  /** ADR-0020: caja cierra o reabre el canal de pedidos por QR de una mesa. El servicio decide si puede (idempotente). */
  async function canalQr(abrir) {
    if (!mesaQr) return setAviso({ tipo: 'error', texto: 'Elige una mesa.' })
    setOcupado(true)
    setAviso(null)
    try {
      const r = await api(`/cafeteria/mesas/${encodeURIComponent(mesaQr)}/qr`, { metodo: 'POST', cuerpo: { sucursal_id: sucursal, accion: abrir ? 'abrir' : 'cerrar' } })
      if (r.estado === 200) setAviso({ tipo: 'ok', texto: abrir ? 'Pedidos por QR abiertos en esa mesa.' : 'Pedidos por QR cerrados en esa mesa.' })
      else setAviso({ tipo: 'error', texto: r.estado === 404 ? 'Esa mesa todavía no tiene QR emitido.' : mensajeError(r.estado, r.datos) })
    } catch {
      setAviso({ tipo: 'error', texto: 'Sin conexión. Vuelve a intentarlo.' })
    } finally {
      setOcupado(false)
    }
  }

  /** Ejecuta una acción y recarga. Si la red cae y la acción es encolable, se guarda con la misma clave. */
  async function hacer(intencion, ruta, cuerpo, exito, encolable) {
    setOcupado(true)
    setAviso(null)
    // Si ya hay acciones guardadas sin conexión, esta se guarda detrás de ellas para que lleguen en el orden en que se hicieron.
    if (encolable && cola && cola.pendientes().length) {
      encolable(undefined)
      refrescarCola()
      setOcupado(false)
      setAviso({ tipo: 'ok', texto: 'Quedó guardado en este equipo detrás de lo pendiente; se enviará en orden.' })
      sincronizar().catch(() => {})
      return { encolado: true }
    }
    try {
      const r = await accion(intencion, ruta, cuerpo)
      if (r.estado === 200) {
        if (exito) setAviso({ tipo: 'ok', texto: exito(r.datos) })
        return r.datos
      }
      setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
      return null
    } catch (e) {
      if (!(e instanceof ApiCaida)) {
        setAviso({ tipo: 'error', texto: 'Error inesperado.' })
        return null
      }
      setSinRed(true)
      if (encolable && cola) {
        encolable(e.clave)
        refrescarCola()
        setAviso({ tipo: 'ok', texto: 'Sin conexión: quedó guardado en este equipo y se enviará solo al volver internet.' })
        return { encolado: true }
      }
      setAviso({ tipo: 'error', texto: 'Sin conexión. Vuelve a presionar cuando regrese: no se duplicará.' })
      return null
    } finally {
      setOcupado(false)
      await cargarSucursal().catch(() => {})
    }
  }

  function detalleLocal(ref) {
    const items = cola ? cola.pendientes().filter((i) => i.cuentaRef === ref) : []
    const unidades = items.flatMap((i, k) => i.tipo !== 'lineas' ? [] : i.cuerpo.items.map((x, n) => ({
      unidad_id: `${i.id}-${n}`, producto: (carta.find((p) => p.producto_id === x.producto_id) || {}).nombre || x.producto_id,
      precio_clp: (carta.find((p) => p.producto_id === x.producto_id) || {}).precio_clp ?? null, cantidad: x.cantidad,
      // Si después de agregarlo se pidió enviar a cocina, ya no se ofrece enviar de nuevo.
      estado: items.slice(k + 1).some((j) => j.tipo === 'comanda') ? 'guardada_envio' : 'guardada' })))
    return { id: ref, local: true, estado: 'abierta', modalidad: 'ordinaria', unidades, pagos: [], version: null,
      total_clp: null, pagado_clp: null, saldo_clp: null }
  }

  async function abrirCuenta(modalidad, mesaId, responsable) {
    const cuerpo = { sucursal_id: sucursal, modalidad, mesa_id: mesaId || null, responsable: responsable || null }
    let ref = null
    const r = await hacer(`abrir:${modalidad}:${mesaId || responsable}`, '/cafeteria/cuentas', cuerpo, () => 'Cuenta abierta.',
      (clave) => { ref = cola.nuevaCuentaLocal(); cola.encolar('abrir', ref, cuerpo, clave) })
    if (r && r.encolado) setCuentaId(ref)
    else if (r) setCuentaId(r.cuenta_id)
  }

  async function agregarALaCuenta() {
    if (detalle.local) {
      cola.encolar('lineas', cuentaId, { items: aItems(carrito) })
      setCarrito([])
      refrescarCola()
      return setDetalle(detalleLocal(cuentaId))
    }
    const cuerpo = { items: aItems(carrito), version_esperada: detalle.version }
    const r = await hacer(`lineas:${cuentaId}:${JSON.stringify(cuerpo)}`, `/cafeteria/cuentas/${cuentaId}/lineas`, cuerpo,
      () => 'Agregado a la cuenta.', (clave) => cola.encolar('lineas', cuentaId, cuerpo, clave))
    if (r) setCarrito([])
    await cargarCuenta(cuentaId)
  }

  async function enviarACocina() {
    if (detalle.local) {
      cola.encolar('comanda', cuentaId)
      refrescarCola()
      setDetalle(detalleLocal(cuentaId))
      return setAviso({ tipo: 'ok', texto: 'Guardado: se enviará a cocina al volver internet.' })
    }
    await hacer(`comanda:${cuentaId}:${detalle.version}`, `/cafeteria/cuentas/${cuentaId}/comandas`, {},
      () => 'Enviado a cocina y barra.', (clave) => cola.encolar('comanda', cuentaId, {}, clave))
    await cargarCuenta(cuentaId)
  }

  async function cancelar(unidadId) {
    const motivo = window.prompt('Motivo de la cancelación')
    if (!motivo) return
    await hacer(`cancelar:${unidadId}`, `/cafeteria/unidades/${unidadId}/cancelacion`, { motivo }, () => 'Producto cancelado.',
      (clave) => cola.encolar('cancelacion', cuentaId, { motivo }, clave, { unidad: unidadId }))
    await cargarCuenta(cuentaId)
  }

  async function cobrar(medio, monto, referencia) {
    const cuerpo = { medio, monto_clp: monto, referencia_externa: referencia }
    const vuelto = vista && vista.saldo_clp !== null && medio === 'efectivo' && monto > vista.saldo_clp ? monto - vista.saldo_clp : 0
    if (detalle.local) { // cuenta abierta sin conexión: el cobro espera junto a ella (ADR-0018)
      cola.encolar('pago', cuentaId, cuerpo, undefined, { aplicado: monto - vuelto })
      refrescarCola()
      setAviso({ tipo: 'ok', texto: `Cobro guardado sin conexión.${vuelto ? ` Vuelto estimado: ${pesos(vuelto)}.` : ''} Se enviará al volver internet.` })
      return true
    }
    const r = await hacer(`pago:${cuentaId}:${medio}:${monto}:${referencia}`, `/cafeteria/cuentas/${cuentaId}/pagos`, cuerpo,
      (d) => (d.cambio_clp ? `Pago registrado. Vuelto: ${pesos(d.cambio_clp)}` : 'Pago registrado.'),
      (clave) => cola.encolar('pago', cuentaId, cuerpo, clave, { aplicado: monto - vuelto }))
    if (r && r.encolado && vuelto) setAviso({ tipo: 'ok', texto: `Sin conexión: el cobro quedó guardado. Vuelto estimado: ${pesos(vuelto)}.` })
    await cargarCuenta(cuentaId)
    return r !== null
  }

  // Lo guardado sin conexión para esta cuenta cambia lo que se muestra: total y saldo estimados (ADR-0018).
  const guardadoCuenta = enCola.pendientes.filter((i) => i.cuentaRef === cuentaId)
  const vista = detalle && (detalle.local || guardadoCuenta.length)
    ? { ...detalle, ...estimarCuenta(detalle, guardadoCuenta, carta), estimado: true,
        pagos: [...detalle.pagos, ...guardadoCuenta.filter((i) => i.tipo === 'pago').map((i) => ({
          pago_id: i.id, medio: i.cuerpo.medio, estado: 'guardado sin conexión', aplicado_clp: i.cuerpo.monto_clp, cambio_clp: 0 }))] }
    : detalle

  // Mesa abierta sin conexión: se muestra ocupada y lleva a su cuenta local (evita abrirla dos veces).
  const localDeMesa = (m) => (enCola.pendientes.find((i) => i.tipo === 'abrir' && i.cuerpo.mesa_id === m.mesa_id) || {}).cuentaRef
  const cuentaDeMesa = (m) => m.cuenta_id || localDeMesa(m)
  const sinMesa = [
    ...abiertas.filter((a) => !a.mesa_id),
    ...enCola.pendientes.filter((i) => i.tipo === 'abrir' && !i.cuerpo.mesa_id)
      .map((i) => ({ cuenta_id: i.cuentaRef, responsable: `${i.cuerpo.responsable} (sin conexión)`, modalidad: i.cuerpo.modalidad, total_clp: null, pagado_clp: 0 })),
  ]

  return (
    <>
      <Barra titulo="Caja" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir} />
      <main className="pagina">
        {errorAmbito && <div className="aviso error" role="alert">{errorAmbito}</div>}
        {aviso && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
        <EstadoConexion sinRed={sinRed} enCola={enCola} onSincronizar={() => sincronizar().catch(() => {})}
          onDescartar={(id) => { cola.descartarConflicto(id); refrescarCola() }} />
        <div className="pestanas" role="tablist">
          {[['venta', 'Venta'], ['turno', 'Turno de caja']].map(([id, nombre]) => (
            <button key={id} role="tab" aria-selected={pestana === id} className={pestana === id ? 'primario' : ''}
              onClick={() => { setPestana(id); setAviso(null) }}>{nombre}</button>
          ))}
        </div>
        {pestana === 'turno' && ambito && <Turno sucursal={sucursal} roles={ambito.roles} cola={cola} enCola={enCola} refrescarCola={refrescarCola} />}
        {pestana === 'venta' && <div className="columnas">
          <section className="panel">
            <h2>Mesas</h2>
            <div className="grilla">
              {mesas.map((m) => (
                <button key={m.cuenta_id || m.mesa_id} className={`mesa ${cuentaDeMesa(m) ? 'ocupada' : ''} ${cuentaDeMesa(m) && cuentaDeMesa(m) === cuentaId ? 'activa' : ''}`}
                  disabled={ocupado}
                  onClick={() => (cuentaDeMesa(m) ? setCuentaId(cuentaDeMesa(m)) : abrirCuenta('ordinaria', m.mesa_id))}>
                  <strong>{m.nombre}</strong>
                  <span className="chico">{m.cuenta_id ? `Saldo ${pesos(m.saldo_clp)}` : localDeMesa(m) ? 'Guardada sin conexión' : 'Libre · abrir'}</span>
                </button>
              ))}
            </div>
            <h3 style={{ marginTop: '1rem' }}>Pedidos por QR</h3>
            <div className="fila">
              <select aria-label="Mesa del QR" value={mesaQr} onChange={(e) => setMesaQr(e.target.value)}>
                <option value="">Mesa…</option>
                {[...new Map(mesas.map((m) => [m.mesa_id, m])).values()].map((m) => <option key={m.mesa_id} value={m.mesa_id}>{m.nombre}</option>)}
              </select>
              <button onClick={() => canalQr(false)} disabled={ocupado}>Cerrar QR</button>
              <button onClick={() => canalQr(true)} disabled={ocupado}>Abrir QR</button>
            </div>
            <h3 style={{ marginTop: '1rem' }}>Sin mesa</h3>
            <ul className="lista">
              {sinMesa.map((a) => (
                <li key={a.cuenta_id}>
                  <button className={a.cuenta_id === cuentaId ? 'primario' : ''} onClick={() => setCuentaId(a.cuenta_id)}>
                    {a.responsable || 'Cliente'} · {a.modalidad === 'virtual' ? 'en línea' : a.modalidad}
                  </button>
                  <span className="chico">{pesos(a.total_clp === null ? null : a.total_clp - a.pagado_clp)}</span>
                </li>
              ))}
            </ul>
            <NuevaSinMesa onAbrir={abrirCuenta} ocupado={ocupado} enLinea={!!ambito && ambito.roles.includes('administracion')} />
          </section>

          {vista ? (
            <Cuenta detalle={vista} carta={carta} carrito={carrito} ocupado={ocupado}
              onSumar={(p) => setCarrito((c) => agregar(c, p))} onRestar={(id) => setCarrito((c) => quitar(c, id))}
              onAgregar={agregarALaCuenta} onEnviar={enviarACocina} onCancelar={cancelar} onCobrar={cobrar} />
          ) : (
            <section className="panel"><p className="chico">Elige una mesa o una cuenta para trabajar.</p></section>
          )}
        </div>}
      </main>
    </>
  )
}

function NuevaSinMesa({ onAbrir, ocupado, enLinea }) {
  const [nombre, setNombre] = useState('')
  const [modalidad, setModalidad] = useState('ordinaria')
  return (
    <form className="fila" style={{ marginTop: '.8rem' }} onSubmit={(e) => { e.preventDefault(); onAbrir(modalidad, null, nombre); setNombre('') }}>
      <input placeholder="Nombre del cliente" value={nombre} onChange={(e) => setNombre(e.target.value)} required style={{ flex: 2 }} />
      <select value={modalidad} onChange={(e) => setModalidad(e.target.value)} style={{ flex: 1 }} aria-label="Tipo de cuenta">
        <option value="ordinaria">Para llevar</option>
        {enLinea && <option value="virtual">Pedido en línea</option>}
      </select>
      <button disabled={ocupado}>Abrir</button>
    </form>
  )
}

function Cuenta({ detalle, carta, carrito, ocupado, onSumar, onRestar, onAgregar, onEnviar, onCancelar, onCobrar }) {
  const porEnviar = detalle.unidades.filter((u) => u.estado === (detalle.local ? 'guardada' : 'registrada')).length
  const abierta = detalle.estado === 'abierta'
  return (
    <section className="panel" style={{ display: 'grid', gap: '1rem' }}>
      <div className="fila" style={{ justifyContent: 'space-between' }}>
        <h2>Cuenta {detalle.modalidad === 'virtual' ? 'en línea' : ''}</h2>
        <span className="total">Saldo {pesos(detalle.saldo_clp)}{detalle.estimado ? ' (estimado)' : ''}</span>
      </div>
      <p className="chico">Total {pesos(detalle.total_clp)} · Pagado {pesos(detalle.pagado_clp)} · Estado: {detalle.estado}</p>
      {detalle.estimado && <p className="chico alerta">Hay acciones guardadas sin conexión: los montos son una estimación con los últimos precios conocidos. Al volver internet, el sistema los confirma.</p>}

      <ul className="lista">
        {detalle.unidades.map((u) => (
          <li key={u.unidad_id}>
            <span className={`estado-${u.estado}`}>{u.cantidad ? `${u.cantidad} × ` : ''}{u.producto} <span className="chico">· {nombreEstado(u.estado)}</span></span>
            <span className="fila">
              {pesos(u.precio_clp)}
              {abierta && ['registrada', 'enviada'].includes(u.estado) && <button className="peligro" onClick={() => onCancelar(u.unidad_id)} disabled={ocupado}>Cancelar</button>}
            </span>
          </li>
        ))}
      </ul>
      {abierta && porEnviar > 0 && <button className="primario" onClick={onEnviar} disabled={ocupado}>Enviar {porEnviar} a cocina y barra</button>}

      {abierta && (
        <>
          <h3>Carta</h3>
          {porEstacion(carta).map((g) => (
            <div key={g.estacion}>
              <p className="chico">{nombreEstacion(g.estacion)}</p>
              <div className="grilla">
                {g.productos.map((p) => (
                  <button key={p.producto_id} onClick={() => onSumar(p)} className="mesa">
                    <strong>{p.nombre}</strong><span className="chico">{pesos(p.precio_clp)}</span>
                  </button>
                ))}
              </div>
            </div>
          ))}
          {carrito.length > 0 && (
            <div className="panel">
              <ul className="lista">
                {carrito.map((x) => (
                  <li key={x.producto_id}>
                    <span>{x.cantidad} × {x.nombre}</span>
                    <span className="fila"><button onClick={() => onRestar(x.producto_id)} aria-label={`Quitar ${x.nombre}`}>−</button>{pesos(x.precio_clp * x.cantidad)}</span>
                  </li>
                ))}
              </ul>
              <div className="fila" style={{ justifyContent: 'space-between', marginTop: '.6rem' }}>
                <span className="chico">Referencia {pesos(totalReferencia(carrito))}</span>
                <button className="primario" onClick={onAgregar} disabled={ocupado}>Agregar a la cuenta</button>
              </div>
            </div>
          )}
          <Cobro saldo={detalle.saldo_clp} ocupado={ocupado} onCobrar={onCobrar} />
        </>
      )}

      {detalle.pagos.length > 0 && (
        <>
          <h3>Pagos</h3>
          <ul className="lista">
            {detalle.pagos.map((p) => (
              <li key={p.pago_id}>
                <span>{p.medio} · {p.estado}{p.revertido ? ' · revertido' : ''}</span>
                <span>{pesos(p.aplicado_clp)}{p.cambio_clp ? ` (vuelto ${pesos(p.cambio_clp)})` : ''}</span>
              </li>
            ))}
          </ul>
          {puedeImprimir(detalle) && <button className="no-imprimir" onClick={imprimirComprobante}>Imprimir comprobante</button>}
        </>
      )}
      {puedeImprimir(detalle) && <Comprobante detalle={detalle} />}
    </section>
  )
}

/** Recibo interno de la cuenta, en ancho de ticket. Solo se ve al imprimir; no es boleta ni factura (VT-01, RF-042). */
function Comprobante({ detalle }) {
  const ahora = new Date().toLocaleString('es-CL', { timeZone: 'America/Santiago', dateStyle: 'short', timeStyle: 'short' })
  return (
    <div className="comprobante solo-imprimir" aria-hidden="true">
      <h2 style={{ textAlign: 'center' }}>Cafetería Fadwa</h2>
      <p className="chico" style={{ textAlign: 'center' }}>{ahora} · cuenta {String(detalle.cuenta_id || detalle.id || '').slice(-6)}</p>
      <table className="tabla">
        <tbody>
          {lineasComprobante(detalle).map((l) => (
            <tr key={`${l.producto}|${l.precio_clp}`}><td>{l.cantidad} × {l.producto}</td><td style={{ textAlign: 'right' }}>{pesos(l.subtotal_clp)}</td></tr>
          ))}
          <tr><td><strong>Total</strong></td><td style={{ textAlign: 'right' }}><strong>{pesos(detalle.total_clp)}</strong></td></tr>
          {pagosComprobante(detalle).map((p, i) => (
            <tr key={i}><td>Pagado con {p.medio}{p.cambio_clp ? ` (vuelto ${pesos(p.cambio_clp)})` : ''}</td><td style={{ textAlign: 'right' }}>{pesos(p.aplicado_clp)}</td></tr>
          ))}
        </tbody>
      </table>
      <p className="chico" style={{ textAlign: 'center', marginTop: '.6rem' }}><strong>{AVISO_COMPROBANTE}</strong></p>
    </div>
  )
}

/** Imprime solo el comprobante: el resto de la pantalla se oculta mientras dura la impresión (ver globals.css). */
function imprimirComprobante() {
  const quitar = () => { document.body.classList.remove('imprime-comprobante'); window.removeEventListener('afterprint', quitar) }
  window.addEventListener('afterprint', quitar)
  document.body.classList.add('imprime-comprobante')
  window.print()
}

function Cobro({ saldo, ocupado, onCobrar }) {
  const [medio, setMedio] = useState('efectivo')
  const [monto, setMonto] = useState('')
  const [referencia, setReferencia] = useState('')
  // Referencia del efectivo fija hasta que el pago se registre: un reintento no crea otro pago.
  const [refEfectivo, setRefEfectivo] = useState(() => `EF-${globalThis.crypto.randomUUID()}`)
  if (saldo !== null && saldo <= 0) return null
  const valor = monto === '' ? saldo : Number(monto) // con saldo desconocido hay que escribir el monto
  const necesitaRef = medio !== 'efectivo'
  return (
    <form className="panel" style={{ display: 'grid', gap: '.6rem' }}
      onSubmit={async (e) => {
        e.preventDefault()
        if (await onCobrar(medio, valor, necesitaRef ? referencia : refEfectivo)) {
          setMonto(''); setReferencia(''); setRefEfectivo(`EF-${globalThis.crypto.randomUUID()}`)
        }
      }}>
      <h3>Cobrar</h3>
      <div className="fila">
        {['efectivo', 'tarjeta', 'transferencia'].map((m) => (
          <button type="button" key={m} className={m === medio ? 'primario' : ''} onClick={() => setMedio(m)}>{m[0].toUpperCase() + m.slice(1)}</button>
        ))}
      </div>
      <label>{saldo === null ? 'Monto recibido (el total no se conoce sin conexión: escríbelo)' : `Monto recibido (vacío = saldo ${pesos(saldo)})`}
        <input inputMode="numeric" value={monto} onChange={(e) => setMonto(e.target.value.replace(/\D/g, ''))} />
      </label>
      {necesitaRef && (
        <label>N.º de comprobante o voucher
          <input value={referencia} onChange={(e) => setReferencia(e.target.value)} required />
        </label>
      )}
      <button className="primario" disabled={ocupado || !(valor > 0)}>Registrar pago de {pesos(valor)}</button>
    </form>
  )
}

function EstadoConexion({ sinRed, enCola, onSincronizar, onDescartar }) {
  const n = enCola.pendientes.length
  if (!sinRed && n === 0 && enCola.conflictos.length === 0) return null
  return (
    <div className="aviso error" role="status">
      {sinRed && <strong>Sin conexión. </strong>}
      {n > 0 && <span>{n === 1 ? '1 acción guardada' : `${n} acciones guardadas`} en este equipo, a la espera de enviarse. </span>}
      {n > 0 && <button onClick={onSincronizar}>Enviar ahora</button>}
      {enCola.conflictos.length > 0 && (
        <div style={{ marginTop: '.5rem' }}>
          <strong>No se pudo aplicar al reconectar:</strong>
          <ul className="lista">
            {enCola.conflictos.map((c) => (
              <li key={c.id}>
                <span>{NOMBRE_ACCION[c.tipo] || c.tipo}: {c.motivo || mensajeError(c.estado, c.datos)}</span>
                <button onClick={() => onDescartar(c.id)}>Entendido</button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}
