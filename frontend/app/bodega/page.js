'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, accion, ApiCaida } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { avisoVencimiento, cantidad, cuerpoLinea, enUbicacion, factorValido, lineaVacia, lineasDePedido, problemasLinea } from '../../lib/bodega.js'
import { fechaChile } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'
import { BodegaYTraslados, Reportes } from './inventario.js'
import { Temperaturas } from './temperaturas.js'
import { Compras } from './compras.js'
import { Correcciones } from './correcciones.js'
import { Precios } from './precios.js'
import { Pagar } from './pagar.js'
import { ListaSemanal } from './lista.js'
import { Pedir, SolicitudesPorAprobar } from './solicitudes.js'
import { ConfigReposicion, Encargos, PedidosRecibidos, Sugerencia } from './reposicion.js'
import { Descongelacion } from './descongelacion.js'

const BASE = '/cafeteria/abastecimiento'

// Pantalla de bodega (Incremento 2): existencias por lote, recepción de mercadería,
// conteos, temperaturas y, para administración, lo que espera aprobación.
// El front no calcula stock ni costos: muestra lo que responde el servicio.
export default function Bodega() {
  const { ambito, sucursal, setSucursal, error: errorAmbito, salir } = useAmbito()
  const [pestana, setPestana] = useState('existencias')
  const [versionReposicion, setVersionReposicion] = useState(0)
  const [existencias, setExistencias] = useState(null) // null: todavía cargando
  const [aviso, setAviso] = useState({ tipo: '', texto: '' })
  const [sinRed, setSinRed] = useState(false)
  const administra = !!ambito && ambito.roles.includes('administracion')
  const compras = !!ambito && ['administracion', 'gerencia', 'finanzas'].some((r) => ambito.roles.includes(r))
  const pide = !!ambito && ['bodega', 'produccion', 'administracion'].some((r) => ambito.roles.includes(r))
  const configura = !!ambito && ['administracion', 'gerencia'].some((r) => ambito.roles.includes(r))
  const encargaCompras = !!ambito && ambito.roles.includes('compras')
  const supervisa = !!ambito && ambito.roles.includes('supervisor')
  const veCorrecciones = supervisa || compras
  const descongela = !!ambito && ['bodega', 'produccion', 'administracion', 'gerencia'].some((r) => ambito.roles.includes(r))
  // El encargado de compras entra directo a sus pedidos.
  useEffect(() => { if (encargaCompras && !administra) setPestana('recibidos') }, [encargaCompras, administra])
  // La supervisión entra directo a sus correcciones (RF-071).
  useEffect(() => { if (supervisa && !administra) setPestana('correcciones') }, [supervisa, administra])

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const r = await api(`${BASE}/${sucursal}/existencias`)
      setSinRed(false)
      if (r.estado === 200) setExistencias(r.datos)
      else setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    } catch (e) {
      if (e instanceof ApiCaida) setSinRed(true)
    }
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  /** Ejecuta una acción, muestra el resultado y recarga. Devuelve true si el servicio la aceptó. */
  async function ejecutar(intencion, ruta, cuerpo, exito) {
    let r
    try {
      r = await accion(intencion, ruta, cuerpo)
    } catch {
      setSinRed(true)
      setAviso({ tipo: 'error', texto: 'Sin conexión: no se registró. Reintenta; no se duplicará.' })
      return false
    }
    await cargar()
    if (r.estado === 200) {
      const t = typeof exito === 'function' ? exito(r.datos) : exito
      setAviso(typeof t === 'string' ? { tipo: 'ok', texto: t } : t) // un resultado puede ser una alerta
      return true
    }
    setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    return false
  }

  const pestanas = [
    ['existencias', 'Inventario total'], ['registro', 'Bodega y traslados'], ['recibir', 'Recibir mercadería'], ['contar', 'Contar'], ['temperaturas', 'Temperaturas'],
    ...(descongela ? [['descongelacion', 'Descongelación']] : []),
    ['reportes', 'Reportes'],
    ...(pide || configura ? [['pedir', 'Pedir compra']] : []),
    ...(compras ? [['compras', 'Compras y facturas'], ['pagar', 'Pagar a proveedores']] : []),
    ...(administra ? [['aprobar', 'Por aprobar']] : []),
    ...(compras || encargaCompras ? [['precios', 'Precios']] : []),
    ...(veCorrecciones ? [['correcciones', 'Correcciones']] : []),
    ...(encargaCompras ? [['recibidos', 'Pedidos recibidos']] : []),
  ]

  return (
    <>
      <Barra titulo="Bodega" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir} />
      <main className="pagina">
        {errorAmbito && <div className="aviso error" role="alert">{errorAmbito}</div>}
        {sinRed && <div className="aviso error" role="status">Sin conexión con el sistema. Lo que ves puede estar desactualizado.</div>}
        {aviso.texto && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
        <div className="pestanas" role="tablist">
          {pestanas.map(([id, nombre]) => (
            <button key={id} role="tab" aria-selected={pestana === id} className={pestana === id ? 'primario' : ''}
              onClick={() => { setPestana(id); setAviso({ tipo: '', texto: '' }) }}>{nombre}</button>
          ))}
        </div>
        {existencias === null && !errorAmbito && <p className="chico">Cargando…</p>}
        {existencias !== null && pestana === 'existencias' && (
          <div className="bloque">
            <ListaSemanal sucursal={sucursal} prepara={administra} ejecutar={ejecutar} />
            <Existencias sucursal={sucursal} existencias={existencias} />
          </div>
        )}
        {ambito && sucursal && pestana === 'registro' && <BodegaYTraslados sucursal={sucursal} roles={ambito.roles} ejecutar={ejecutar} />}
        {ambito && sucursal && pestana === 'reportes' && <Reportes sucursal={sucursal} roles={ambito.roles} ejecutar={ejecutar} />}
        {existencias !== null && pestana === 'recibir' && <Recibir sucursal={sucursal} insumos={existencias} ejecutar={ejecutar} />}
        {existencias !== null && pestana === 'contar' && <Contar sucursal={sucursal} insumos={existencias} ejecutar={ejecutar} />}
        {pestana === 'temperaturas' && <Temperaturas sucursal={sucursal} ejecutar={ejecutar}
          nombreSucursal={ambito && (ambito.sucursales.find((x) => x.sucursal_id === sucursal) || {}).nombre} />}
        {existencias !== null && pestana === 'descongelacion' && descongela && (
          <Descongelacion sucursal={sucursal} insumos={existencias} ejecutar={ejecutar} />
        )}
        {existencias !== null && pestana === 'pedir' && (pide || configura) && (
          <div className="bloque">
            <Sugerencia sucursal={sucursal} autoriza={administra} ejecutar={ejecutar} version={versionReposicion}
              alAutorizar={() => setVersionReposicion((v) => v + 1)} />
            {administra && <Encargos sucursal={sucursal} puedeCambiar={administra} ejecutar={ejecutar} version={versionReposicion} />}
            {configura && <ConfigReposicion sucursal={sucursal} insumos={existencias} ejecutar={ejecutar} alGuardar={() => setVersionReposicion((v) => v + 1)} />}
            {pide && <Pedir sucursal={sucursal} insumos={existencias} ejecutar={ejecutar} />}
          </div>
        )}
        {existencias !== null && pestana === 'compras' && compras && <Compras sucursal={sucursal} insumos={existencias} roles={ambito.roles} ejecutar={ejecutar} />}
        {ambito && pestana === 'pagar' && compras && <Pagar sucursal={sucursal} roles={ambito.roles} ejecutar={ejecutar} />}
        {existencias !== null && pestana === 'aprobar' && administra && <PorAprobar sucursal={sucursal} insumos={existencias} ejecutar={ejecutar} />}
        {pestana === 'recibidos' && encargaCompras && <PedidosRecibidos />}
        {ambito && sucursal && pestana === 'precios' && (compras || encargaCompras) && <Precios sucursal={sucursal} roles={ambito.roles} ejecutar={ejecutar} />}
        {ambito && sucursal && pestana === 'correcciones' && veCorrecciones && <Correcciones sucursal={sucursal} roles={ambito.roles} ejecutar={ejecutar} />}
      </main>
    </>
  )
}

function nombreInsumo(insumos, id) {
  const i = insumos.find((x) => x.insumo_id === id)
  return i ? i.nombre : id
}

function Existencias({ sucursal, existencias }) {
  const [elegido, setElegido] = useState('')
  const [lotes, setLotes] = useState([])

  useEffect(() => {
    if (!elegido || !sucursal) return
    api(`${BASE}/${sucursal}/insumos/${elegido}/lotes`).then((r) => setLotes(r.estado === 200 ? r.datos : [])).catch(() => {})
  }, [elegido, sucursal])

  if (!existencias.length) return <p className="chico">No hay insumos registrados.</p>
  const unidad = (existencias.find((x) => x.insumo_id === elegido) || {}).unidad
  return (
    <div className="columnas">
      <section className="panel">
        <h2>Inventario total</h2>
        <p className="chico">Todos los insumos del local: lo de la bodega más lo de la cocina.</p>
        <table className="tabla">
          <thead><tr><th>Insumo</th><th>Bodega</th><th>Cocina</th><th>Total</th><th>Próximo vencimiento</th></tr></thead>
          <tbody>
            {existencias.map((x) => {
              const av = avisoVencimiento(x.proximo_vencimiento)
              return (
                <tr key={x.insumo_id} className={x.insumo_id === elegido ? 'elegida' : ''} onClick={() => setElegido(x.insumo_id)} style={{ cursor: 'pointer' }}>
                  <td>
                    {x.nombre}
                    {Number(x.saldo) - Number(x.no_apto) <= 0 && <div className="alerta chico">Agotado</div>}
                    {Number(enUbicacion(x, 'operativa').disponible) <= 0 && Number(enUbicacion(x, 'almacen').disponible) > 0 && <div className="alerta chico">Falta en la cocina: traer de la bodega</div>}
                    {Number(x.en_cuarentena) > 0 && <div className="chico">En cuarentena: {cantidad(x.en_cuarentena, x.unidad)}</div>}
                    {Number(x.sin_lote) > 0 && <div className="alerta chico">Usado sin lote registrado: {cantidad(x.sin_lote, x.unidad)}</div>}
                    {Number(x.no_apto) > 0 && <div className="alerta chico">Vencido o bloqueado (no se usa): {cantidad(x.no_apto, x.unidad)}</div>}
                  </td>
                  <td>{cantidad(enUbicacion(x, 'almacen').saldo, x.unidad)}</td>
                  <td>{cantidad(enUbicacion(x, 'operativa').saldo, x.unidad)}</td>
                  <td>{cantidad(x.saldo, x.unidad)}</td>
                  <td>{x.proximo_vencimiento || '—'} {av && <span className="alerta">({av})</span>}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </section>
      <section className="panel">
        <h2>Lotes {elegido && `de ${nombreInsumo(existencias, elegido)}`}</h2>
        {!elegido && <p className="chico">Toca un insumo para ver sus lotes (lo primero en vencer es lo primero en salir).</p>}
        {elegido && lotes.length === 0 && <p className="chico">Sin lotes.</p>}
        {elegido && lotes.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Recibido</th><th>Fecha límite</th><th>Estado</th><th>Saldo</th><th>Dónde</th></tr></thead>
            <tbody>
              {lotes.map((l) => (
                <tr key={l.lote_id}>
                  <td>{l.fecha_recepcion}{l.lote_proveedor && <div className="chico">Lote {l.lote_proveedor}</div>}</td>
                  <td>{l.fecha_limite || '—'}</td>
                  <td className={l.estado === 'disponible' ? '' : 'alerta'}>{l.estado}</td>
                  <td>{cantidad(l.saldo, unidad)}</td>
                  <td>{Object.entries(l.donde || {}).map(([d, q]) => `${d} ${cantidad(q, unidad)}`).join(' · ') || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  )
}

function Recibir({ sucursal, insumos, ejecutar }) {
  const [proveedores, setProveedores] = useState([])
  const [ordenes, setOrdenes] = useState([])
  const [proveedor, setProveedor] = useState('')
  const [orden, setOrden] = useState('')
  const [pedidos, setPedidos] = useState([])
  const [pedido, setPedido] = useState('')
  const [guia, setGuia] = useState('')
  const [guardados, setGuardados] = useState({})
  const [lineas, setLineas] = useState([lineaVacia()])
  const [ocupado, setOcupado] = useState(false)
  const borrador = useRef(crypto.randomUUID()) // una recepción = una intención, aunque se reintente

  useEffect(() => {
    if (!sucursal) return
    api(`${BASE}/${sucursal}/proveedores`).then((r) => r.estado === 200 && setProveedores(r.datos)).catch(() => {})
    api(`${BASE}/${sucursal}/ordenes`).then((r) => r.estado === 200 && setOrdenes(r.datos)).catch(() => {})
    api(`${BASE}/${sucursal}/pedidos-por-recibir`).then((r) => r.estado === 200 && setPedidos(r.datos)).catch(() => {})
    api(`/cafeteria/inventario/${sucursal}`).then((r) => r.estado === 200 && setGuardados(Object.fromEntries(r.datos.productos.map((p) => [p.insumo_id, p.guardado])))).catch(() => {})
  }, [sucursal])

  function elegirPedido(id) {
    setPedido(id)
    const p = pedidos.find((x) => x.pedido_id === id)
    if (!p) return
    setOrden('')
    setLineas(lineasDePedido(p))
  }

  function elegirOrden(id) {
    setOrden(id)
    const o = ordenes.find((x) => x.orden_id === id)
    if (!o) return
    setPedido('')
    setProveedor(o.proveedor_id)
    setLineas(o.lineas.filter((l) => Number(l.pendiente) > 0).map((l) => ({ ...lineaVacia(), insumo_id: l.insumo_id, recibida: String(Number(l.pendiente)) })))
  }

  function cambiar(i, campo, valor) {
    setLineas((ls) => ls.map((l, j) => (j === i ? { ...l, [campo]: valor } : l)))
  }

  const problemas = lineas.flatMap((l, i) => problemasLinea(l).map((p) => `Línea ${i + 1}: ${p}`))
  if (!proveedor) problemas.unshift('Elige el proveedor.')
  const recibibles = ordenes.filter((o) => o.estado !== 'borrador')

  async function registrar() {
    setOcupado(true)
    const ok = await ejecutar(`recepcion:${borrador.current}`, `${BASE}/${sucursal}/recepciones`,
      { proveedor_id: proveedor, orden_id: orden || null, pedido_id: pedido || null, guia: guia || null, lineas: lineas.map(cuerpoLinea) },
      'Recepción registrada. Lo conforme quedó en el lugar donde se guardó; lo rechazado no entró.')
    if (ok) {
      borrador.current = crypto.randomUUID()
      setLineas([lineaVacia()]); setOrden(''); setPedido(''); setGuia('')
      api(`${BASE}/${sucursal}/pedidos-por-recibir`).then((r) => r.estado === 200 && setPedidos(r.datos)).catch(() => {})
      api(`${BASE}/${sucursal}/ordenes`).then((r) => r.estado === 200 && setOrdenes(r.datos)).catch(() => {})
    }
    setOcupado(false)
  }

  return (
    <section className="panel bloque">
      <h2>Recibir mercadería</h2>
      <p className="chico">Registra lo que llegó físicamente. Lo rechazado no entra; lo dudoso queda en cuarentena hasta que administración lo revise. La factura se registra aparte y no suma inventario.</p>
      <div className="campos">
        <label>Orden de compra (opcional)
          <select value={orden} onChange={(e) => elegirOrden(e.target.value)}>
            <option value="">Sin orden</option>
            {recibibles.map((o) => <option key={o.orden_id} value={o.orden_id}>{o.proveedor} · {o.estado}</option>)}
          </select>
        </label>
        {pedidos.length > 0 && (
          <label>Pedido al encargado de compras (opcional)
            <select value={pedido} onChange={(e) => elegirPedido(e.target.value)}>
              <option value="">Sin pedido</option>
              {pedidos.map((p) => <option key={p.pedido_id} value={p.pedido_id}>{fechaChile(p.creado_en)} · {p.lineas.map((l) => nombreInsumo(insumos, l.insumo_id)).join(', ')}</option>)}
            </select>
          </label>
        )}
        <label>Proveedor
          <select value={proveedor} onChange={(e) => setProveedor(e.target.value)} disabled={!!orden}>
            <option value="">Elegir…</option>
            {proveedores.map((p) => <option key={p.proveedor_id} value={p.proveedor_id}>{p.razon_social}</option>)}
          </select>
        </label>
        <label>Guía de despacho (opcional)<input value={guia} onChange={(e) => setGuia(e.target.value)} /></label>
      </div>
      {lineas.map((l, i) => (
        <fieldset key={i} className="panel campos" style={{ border: '1px dashed var(--line)' }}>
          <label>Insumo
            <select value={l.insumo_id} onChange={(e) => cambiar(i, 'insumo_id', e.target.value)}>
              <option value="">Elegir…</option>
              {insumos.map((x) => <option key={x.insumo_id} value={x.insumo_id}>{x.nombre}</option>)}
            </select>
          </label>
          <label>Recibido<input inputMode="decimal" value={l.recibida} onChange={(e) => cambiar(i, 'recibida', e.target.value)} /></label>
          <label>Rechazado<input inputMode="decimal" value={l.rechazada} onChange={(e) => cambiar(i, 'rechazada', e.target.value)} /></label>
          <label>En cuarentena<input inputMode="decimal" value={l.cuarentena} onChange={(e) => cambiar(i, 'cuarentena', e.target.value)} /></label>
          <label>Motivo de rechazo o cuarentena<input value={l.motivo} onChange={(e) => cambiar(i, 'motivo', e.target.value)} /></label>
          <label>Unidades por paquete (factor)<input inputMode="decimal" placeholder="1" value={l.factor} onChange={(e) => cambiar(i, 'factor', e.target.value)} /></label>
          <label>Vence (proveedor)<input type="date" value={l.vencimiento} onChange={(e) => cambiar(i, 'vencimiento', e.target.value)} /></label>
          <label>Dónde se guarda
            <select value={l.ubicacion_id} onChange={(e) => cambiar(i, 'ubicacion_id', e.target.value)}>
              <option value="">{l.insumo_id ? `Lo de siempre (${insumos.find((x) => x.insumo_id === l.insumo_id)?.ubicaciones?.find((u) => u.tipo === (guardados[l.insumo_id] === false ? 'operativa' : 'almacen'))?.nombre || 'bodega'})` : 'Lo de siempre'}</option>
              {(insumos[0]?.ubicaciones || []).map((u) => <option key={u.ubicacion_id} value={u.ubicacion_id}>{u.nombre}</option>)}
            </select>
          </label>
          <label>Lote del proveedor<input value={l.lote_proveedor} onChange={(e) => cambiar(i, 'lote_proveedor', e.target.value)} /></label>
          <label>Costo por paquete $ (vacío si no se sabe)<input inputMode="decimal" value={l.costo_unitario_clp} onChange={(e) => cambiar(i, 'costo_unitario_clp', e.target.value)} /></label>
          {lineas.length > 1 && <button className="peligro" onClick={() => setLineas((ls) => ls.filter((_, j) => j !== i))}>Quitar línea</button>}
        </fieldset>
      ))}
      <div className="fila">
        <button onClick={() => setLineas((ls) => [...ls, lineaVacia()])}>Agregar línea</button>
        <button className="primario" disabled={ocupado || problemas.length > 0} onClick={registrar}>Registrar recepción</button>
      </div>
      {problemas.length > 0 && <ul className="chico">{problemas.map((p) => <li key={p}>{p}</li>)}</ul>}
    </section>
  )
}

function Contar({ sucursal, insumos, ejecutar }) {
  const [insumo, setInsumo] = useState('')
  const [fisica, setFisica] = useState('')
  const [causa, setCausa] = useState('conteo de cierre')
  const lugares = (insumos[0] && insumos[0].ubicaciones) || []
  const [donde, setDonde] = useState('')
  const intento = useRef(crypto.randomUUID())
  const valido = donde && insumo && fisica !== '' && Number(fisica.replace(',', '.')) >= 0 && causa.trim()

  async function registrar() {
    const ok = await ejecutar(`conteo:${intento.current}`, `${BASE}/${sucursal}/conteos`,
      { insumo_id: insumo, ubicacion_id: donde, cantidad_fisica: Number(fisica.replace(',', '.')), causa: causa.trim() },
      (d) => (Number(d.diferencia) === 0 ? 'Conteo registrado: coincide con el sistema.'
        : `Conteo registrado con diferencia de ${Number(d.diferencia)}. Administración revisará el ajuste.`))
    if (ok) { intento.current = crypto.randomUUID(); setFisica('') }
  }

  return (
    <section className="panel bloque">
      <h2>Contar inventario</h2>
      <p className="chico">Cuenta la bodega y la cocina por separado: anota lo que hay físicamente en el lugar que estás contando. Si no coincide, queda la diferencia para que administración la apruebe o rechace; nadie más ajusta el inventario.</p>
      <div className="campos">
        <label>Dónde cuentas
          <select value={donde} onChange={(e) => setDonde(e.target.value)}>
            <option value="">Elegir…</option>
            {lugares.map((u) => <option key={u.ubicacion_id} value={u.ubicacion_id}>{u.nombre}</option>)}
          </select>
        </label>
        <label>Insumo
          <select value={insumo} onChange={(e) => setInsumo(e.target.value)}>
            <option value="">Elegir…</option>
            {insumos.map((x) => <option key={x.insumo_id} value={x.insumo_id}>{x.nombre} ({x.unidad})</option>)}
          </select>
        </label>
        <label>Cantidad contada<input inputMode="decimal" value={fisica} onChange={(e) => setFisica(e.target.value)} /></label>
        <label>Causa<input value={causa} onChange={(e) => setCausa(e.target.value)} /></label>
        <button className="primario" disabled={!valido} onClick={registrar}>Registrar conteo</button>
      </div>
    </section>
  )
}

const NOMBRE_DIFERENCIA = {
  faltante: 'Facturado sin recibir', excedente: 'Recibido sin facturar', precio: 'Precio distinto al pactado',
  sin_orden: 'Fuera de la orden', sin_insumo: 'Ítem sin insumo asociado', rechazo: 'Rechazo en recepción',
}

// Asocia el ítem del proveedor a un insumo. «Trae» convierte su unidad: si factura cajas de 12 y la bodega
// recibe unidades, cada unidad facturada trae 12 (1 si factura en la misma unidad que se recibe).
function Asociar({ insumos, onAsociar }) {
  const [insumo, setInsumo] = useState('')
  const [factor, setFactor] = useState('1')
  const f = factorValido(factor)
  return (
    <div className="fila">
      <select aria-label="Insumo al que corresponde" value={insumo} onChange={(e) => setInsumo(e.target.value)} style={{ maxWidth: 200 }}>
        <option value="">¿Qué insumo es?</option>
        {insumos.map((x) => <option key={x.insumo_id} value={x.insumo_id}>{x.nombre}</option>)}
      </select>
      <label className="chico">Cada unidad facturada trae
        <input aria-label="Unidades de compra por unidad facturada" inputMode="decimal" value={factor} onChange={(e) => setFactor(e.target.value)} style={{ maxWidth: 80 }} />
      </label>
      <button className="primario" disabled={!insumo || f === null} onClick={() => onAsociar(insumo, f)}>Asociar</button>
    </div>
  )
}

function Decision({ etiqueta, opciones, onDecidir }) {
  const [motivo, setMotivo] = useState('')
  return (
    <div className="fila">
      <input aria-label={`Motivo: ${etiqueta}`} placeholder="Motivo" value={motivo} onChange={(e) => setMotivo(e.target.value)} style={{ maxWidth: 260 }} />
      {opciones.map(([valor, nombre, clase]) => (
        <button key={valor} className={clase || ''} disabled={!motivo.trim()} onClick={() => onDecidir(valor, motivo.trim())}>{nombre}</button>
      ))}
    </div>
  )
}

function PorAprobar({ sucursal, insumos, ejecutar }) {
  const [datos, setDatos] = useState({ cuarentena: [], conteos: [], ordenes: [], diferencias: [] })

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const leer = (ruta) => api(ruta).then((r) => (r.estado === 200 ? r.datos : [])).catch(() => [])
    const [cuarentena, conteos, ordenes, diferencias] = await Promise.all([
      leer(`${BASE}/${sucursal}/cuarentena`), leer(`${BASE}/${sucursal}/conteos`), leer(`${BASE}/${sucursal}/ordenes`), leer(`${BASE}/diferencias`),
    ])
    setDatos({ cuarentena, conteos, ordenes: ordenes.filter((o) => o.estado === 'borrador'), diferencias })
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  async function decidir(intencion, ruta, cuerpo, exito) {
    await ejecutar(intencion, ruta, cuerpo, exito)
    await cargar()
  }

  const nada = Object.values(datos).every((x) => x.length === 0)
  return (
    <section className="bloque">
      {nada && <p className="chico">No hay nada esperando aprobación.</p>}
      {datos.cuarentena.length > 0 && (
        <div className="panel bloque">
          <h2>Lotes en cuarentena</h2>
          <ul className="lista">
            {datos.cuarentena.map((l) => (
              <li key={l.lote_id}>
                <span>{nombreInsumo(insumos, l.insumo_id)} · {Number(l.cantidad)} · recibido {l.fecha_recepcion}<div className="chico">{l.motivo}</div></span>
                <Decision etiqueta={l.lote_id} opciones={[['disponible', 'Liberar', 'primario'], ['bloqueado', 'Bloquear', 'peligro']]}
                  onDecidir={(d, m) => decidir(`cuarentena:${l.lote_id}`, `${BASE}/lotes/${l.lote_id}/cuarentena`, { decision: d, motivo: m },
                    d === 'disponible' ? 'Lote liberado: ya suma al inventario.' : 'Lote bloqueado: no se usará.')} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {datos.conteos.length > 0 && (
        <div className="panel bloque">
          <h2>Diferencias de conteo</h2>
          <ul className="lista">
            {datos.conteos.map((c) => (
              <li key={c.conteo_id}>
                <span>{nombreInsumo(insumos, c.insumo_id)} en {(c.ubicacion || '').toLowerCase()}: contado {Number(c.contado)}, sistema {Number(c.sistema)} (diferencia {Number(c.diferencia)})<div className="chico">{c.causa}</div></span>
                <Decision etiqueta={c.conteo_id} opciones={[['aprobado', 'Ajustar', 'primario'], ['rechazado', 'No ajustar']]}
                  onDecidir={(d, m) => decidir(`conteo-resolucion:${c.conteo_id}`, `${BASE}/conteos/${c.conteo_id}/resolucion`, { decision: d, motivo: m },
                    d === 'aprobado' ? 'Ajuste aprobado y registrado en el informe.' : 'Diferencia rechazada; el inventario no cambia.')} />
              </li>
            ))}
          </ul>
        </div>
      )}
      {datos.ordenes.length > 0 && (
        <div className="panel bloque">
          <h2>Órdenes de compra por aprobar</h2>
          <ul className="lista">
            {datos.ordenes.map((o) => (
              <li key={o.orden_id}>
                <span>{o.proveedor}<div className="chico">{o.lineas.map((l) => `${nombreInsumo(insumos, l.insumo_id)} ${Number(l.pedido)}`).join(', ')}</div></span>
                <button className="primario" onClick={() => decidir(`orden:${o.orden_id}`, `${BASE}/ordenes/${o.orden_id}/aprobacion`, {}, 'Orden aprobada.')}>Aprobar</button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <SolicitudesPorAprobar sucursal={sucursal} insumos={insumos} ejecutar={ejecutar} alCambiar={cargar} />
      {datos.diferencias.length > 0 && (
        <div className="panel bloque">
          <h2>Diferencias con proveedores</h2>
          <ul className="lista">
            {datos.diferencias.map((d) => (
              <li key={d.diferencia_id}>
                <span>
                  {NOMBRE_DIFERENCIA[d.tipo] || d.tipo}
                  {d.insumo_id && ` · ${nombreInsumo(insumos, d.insumo_id)}`}
                  {d.descripcion && ` · «${d.descripcion}»`}
                  {d.esperado !== null && ` · esperado ${Number(d.esperado)}`}{d.observado !== null && `, observado ${Number(d.observado)}`}
                  {d.folio && <div className="chico">{d.proveedor} · factura {d.folio}</div>}
                </span>
                {d.tipo === 'sin_insumo'
                  ? <Asociar insumos={insumos} onAsociar={(insumo, factor) => decidir(`asociar:${d.diferencia_id}`, `${BASE}/diferencias/${d.diferencia_id}/asociacion`,
                      { insumo_id: insumo, factor }, (r) => (r.diferencias.length
                        ? { tipo: 'error', texto: `Ítem asociado y recordado para las próximas facturas. Al compararlo con lo recibido quedaron ${r.diferencias.length} diferencia(s).` }
                        : 'Ítem asociado y recordado para las próximas facturas de este proveedor.'))} />
                  : <button onClick={() => decidir(`diferencia:${d.diferencia_id}`, `${BASE}/diferencias/${d.diferencia_id}/aprobacion`, {}, 'Diferencia aprobada.')}>Aprobar</button>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  )
}
