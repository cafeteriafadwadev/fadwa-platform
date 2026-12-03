'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, accion, ApiCaida } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { agregar, aItems, porEstacion, quitar, totalReferencia } from '../../lib/carrito.js'
import { nombreEstacion, nombreEstado, pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'

// Caja: mesas, cuenta abierta, carta, envío a cocina y cobro.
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
  const [ocupado, setOcupado] = useState(false)

  const cargarSucursal = useCallback(async () => {
    if (!sucursal) return
    const [m, c, a] = await Promise.all([
      api(`/cafeteria/sucursales/${sucursal}/mesas`),
      api(`/cafeteria/sucursales/${sucursal}/carta`),
      api(`/cafeteria/sucursales/${sucursal}/cuentas-abiertas`),
    ])
    if (m.estado === 200) setMesas(m.datos)
    if (c.estado === 200) setCarta(c.datos)
    if (a.estado === 200) setAbiertas(a.datos)
  }, [sucursal])

  const cargarCuenta = useCallback(async (id) => {
    if (!id) return setDetalle(null)
    const r = await api(`/cafeteria/cuentas/${id}/detalle`)
    if (r.estado === 200) setDetalle(r.datos)
    else setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
  }, [])

  useEffect(() => { cargarSucursal().catch(() => setAviso({ tipo: 'error', texto: 'No hay conexión con el sistema.' })) }, [cargarSucursal])
  useEffect(() => { cargarCuenta(cuentaId).catch(() => {}) }, [cuentaId, cargarCuenta])

  /** Ejecuta una acción y recarga. Si la red cae, la misma intención reusa su clave al reintentar. */
  async function hacer(intencion, ruta, cuerpo, exito) {
    setOcupado(true)
    setAviso(null)
    try {
      const r = await accion(intencion, ruta, cuerpo)
      if (r.estado === 200) {
        if (exito) setAviso({ tipo: 'ok', texto: exito(r.datos) })
        return r.datos
      }
      setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
      return null
    } catch (e) {
      setAviso({ tipo: 'error', texto: e instanceof ApiCaida ? 'Sin conexión. Vuelve a presionar: no se duplicará.' : 'Error inesperado.' })
      return null
    } finally {
      setOcupado(false)
      await cargarSucursal().catch(() => {})
    }
  }

  async function abrirCuenta(modalidad, mesaId, responsable) {
    const cuerpo = { sucursal_id: sucursal, modalidad, mesa_id: mesaId || null, responsable: responsable || null }
    const r = await hacer(`abrir:${modalidad}:${mesaId || responsable}`, '/cafeteria/cuentas', cuerpo, () => 'Cuenta abierta.')
    if (r) setCuentaId(r.cuenta_id || r.id)
  }

  async function agregarALaCuenta() {
    const cuerpo = { items: aItems(carrito), version_esperada: detalle.version }
    const r = await hacer(`lineas:${cuentaId}:${JSON.stringify(cuerpo)}`, `/cafeteria/cuentas/${cuentaId}/lineas`, cuerpo, () => 'Agregado a la cuenta.')
    if (r) setCarrito([])
    await cargarCuenta(cuentaId)
  }

  async function enviarACocina() {
    await hacer(`comanda:${cuentaId}:${detalle.version}`, `/cafeteria/cuentas/${cuentaId}/comandas`, {}, () => 'Enviado a cocina y barra.')
    await cargarCuenta(cuentaId)
  }

  async function cancelar(unidadId) {
    const motivo = window.prompt('Motivo de la cancelación')
    if (!motivo) return
    await hacer(`cancelar:${unidadId}`, `/cafeteria/unidades/${unidadId}/cancelacion`, { motivo }, () => 'Producto cancelado.')
    await cargarCuenta(cuentaId)
  }

  async function cobrar(medio, monto, referencia) {
    const cuerpo = { medio, monto_clp: monto, referencia_externa: referencia }
    const r = await hacer(`pago:${cuentaId}:${medio}:${monto}:${referencia}`, `/cafeteria/cuentas/${cuentaId}/pagos`, cuerpo,
      (d) => (d.cambio_clp ? `Pago registrado. Vuelto: ${pesos(d.cambio_clp)}` : 'Pago registrado.'))
    await cargarCuenta(cuentaId)
    return r !== null
  }

  const cuentaDeMesa = (m) => m.cuenta_id
  const sinMesa = abiertas.filter((a) => !a.mesa_id)

  return (
    <>
      <Barra titulo="Caja" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir} />
      <main className="pagina">
        {errorAmbito && <div className="aviso error" role="alert">{errorAmbito}</div>}
        {aviso && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
        <div className="columnas">
          <section className="panel">
            <h2>Mesas</h2>
            <div className="grilla">
              {mesas.map((m) => (
                <button key={m.mesa_id} className={`mesa ${m.cuenta_id ? 'ocupada' : ''} ${m.cuenta_id && m.cuenta_id === cuentaId ? 'activa' : ''}`}
                  disabled={ocupado}
                  onClick={() => (cuentaDeMesa(m) ? setCuentaId(m.cuenta_id) : abrirCuenta('ordinaria', m.mesa_id))}>
                  <strong>{m.nombre}</strong>
                  <span className="chico">{m.cuenta_id ? `Saldo ${pesos(m.saldo_clp)}` : 'Libre · abrir'}</span>
                </button>
              ))}
            </div>
            <h3 style={{ marginTop: '1rem' }}>Sin mesa</h3>
            <ul className="lista">
              {sinMesa.map((a) => (
                <li key={a.cuenta_id}>
                  <button className={a.cuenta_id === cuentaId ? 'primario' : ''} onClick={() => setCuentaId(a.cuenta_id)}>
                    {a.responsable || 'Cliente'} · {a.modalidad === 'virtual' ? 'en línea' : a.modalidad}
                  </button>
                  <span className="chico">{pesos(a.total_clp - a.pagado_clp)}</span>
                </li>
              ))}
            </ul>
            <NuevaSinMesa onAbrir={abrirCuenta} ocupado={ocupado} enLinea={!!ambito && ambito.roles.includes('administracion')} />
          </section>

          {detalle ? (
            <Cuenta detalle={detalle} carta={carta} carrito={carrito} ocupado={ocupado}
              onSumar={(p) => setCarrito((c) => agregar(c, p))} onRestar={(id) => setCarrito((c) => quitar(c, id))}
              onAgregar={agregarALaCuenta} onEnviar={enviarACocina} onCancelar={cancelar} onCobrar={cobrar} />
          ) : (
            <section className="panel"><p className="chico">Elige una mesa o una cuenta para trabajar.</p></section>
          )}
        </div>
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
  const porEnviar = detalle.unidades.filter((u) => u.estado === 'registrada').length
  const abierta = detalle.estado === 'abierta'
  return (
    <section className="panel" style={{ display: 'grid', gap: '1rem' }}>
      <div className="fila" style={{ justifyContent: 'space-between' }}>
        <h2>Cuenta {detalle.modalidad === 'virtual' ? 'en línea' : ''}</h2>
        <span className="total">Saldo {pesos(detalle.saldo_clp)}</span>
      </div>
      <p className="chico">Total {pesos(detalle.total_clp)} · Pagado {pesos(detalle.pagado_clp)} · Estado: {detalle.estado}</p>

      <ul className="lista">
        {detalle.unidades.map((u) => (
          <li key={u.unidad_id}>
            <span className={`estado-${u.estado}`}>{u.producto} <span className="chico">· {nombreEstado(u.estado)}</span></span>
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
        </>
      )}
    </section>
  )
}

function Cobro({ saldo, ocupado, onCobrar }) {
  const [medio, setMedio] = useState('efectivo')
  const [monto, setMonto] = useState('')
  const [referencia, setReferencia] = useState('')
  // Referencia del efectivo fija hasta que el pago se registre: un reintento no crea otro pago.
  const [refEfectivo, setRefEfectivo] = useState(() => `EF-${globalThis.crypto.randomUUID()}`)
  if (saldo <= 0) return null
  const valor = monto === '' ? saldo : Number(monto)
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
      <label>Monto recibido (vacío = saldo {pesos(saldo)})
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
