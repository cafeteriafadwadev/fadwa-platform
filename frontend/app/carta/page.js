'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, accion, ApiCaida } from '../../lib/api.js'
import { Barra, useAmbito } from '../../lib/ambito.js'
import { precioDeTexto, problemaPrecio, resumenPendiente, textoCanalQr } from '../../lib/carta.js'
import { nombreEstacion, pesos } from '../../lib/formato.js'
import { mensajeError } from '../../lib/mensajes.js'
import { CicloVida } from './ciclo_vida.js'
import { ComercialCarta } from './comercial_carta.js'

// Carta y QR de mesa (RF-010, RF-050): cambiar precios, publicar la carta que ve el público y emitir el QR de cada mesa.
// El front no decide nada: muestra lo que responde el servicio, que valida permisos y datos igual.
export default function Carta() {
  const { ambito, sucursal, setSucursal, error: errorAmbito, salir } = useAmbito()
  const [estado, setEstado] = useState(null)
  const [pestana, setPestana] = useState('carta')
  const [mesas, setMesas] = useState(null)
  const [precios, setPrecios] = useState({})
  const [motivo, setMotivo] = useState('')
  const [qr, setQr] = useState(null) // QR recién emitido: solo vive aquí, el servicio no lo vuelve a mostrar
  const [aviso, setAviso] = useState({ tipo: '', texto: '' })
  const [ocupado, setOcupado] = useState(false)
  const [sinRed, setSinRed] = useState(false)
  const cambiaPrecios = !!ambito && ambito.roles.includes('gerencia')
  const gestiona = !!ambito && ['administracion', 'gerencia'].some((r) => ambito.roles.includes(r))

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const [c, m] = await Promise.all([api(`/cafeteria/sucursales/${sucursal}/carta-publica`), api(`/cafeteria/sucursales/${sucursal}/mesas-qr`)])
      setSinRed(false)
      if (c.estado === 200) setEstado(c.datos)
      else setAviso({ tipo: 'error', texto: mensajeError(c.estado, c.datos) })
      if (m.estado === 200) setMesas(m.datos)
    } catch (e) {
      if (e instanceof ApiCaida) setSinRed(true)
    }
  }, [sucursal])
  useEffect(() => { setQr(null); setPrecios({}); setEstado(null); setMesas(null); cargar() }, [cargar])

  /** Hace una acción del servicio, avisa y recarga. Devuelve true si se aceptó. */
  async function ejecutar(intencion, ruta, cuerpo, exito) {
    setOcupado(true)
    setAviso({ tipo: '', texto: '' })
    try {
      const r = await accion(intencion, ruta, cuerpo)
      if (r.estado === 200) {
        setAviso({ tipo: 'ok', texto: exito(r.datos) })
        await cargar()
        return true
      }
      setAviso({ tipo: 'error', texto: mensajeError(r.estado, r.datos) })
    } catch {
      setAviso({ tipo: 'error', texto: 'Sin conexión: no se registró. Reintenta; no se duplicará.' })
    } finally {
      setOcupado(false)
    }
    return false
  }

  async function guardarPrecio(p) {
    const precio = precioDeTexto(precios[p.producto_id])
    if (precio === null) return setAviso({ tipo: 'error', texto: 'Escribe el precio en pesos, sin decimales y mayor que cero.' })
    const ok = await ejecutar(`precio:${sucursal}:${p.producto_id}:${precio}`,
      `/cafeteria/sucursales/${sucursal}/productos/${encodeURIComponent(p.producto_id)}/precio`, { precio_clp: precio, motivo },
      (d) => (d.cambio
        ? `${p.nombre}: ahora ${pesos(d.precio_clp)} en caja y cocina. El público lo verá al publicar la carta.`
        : `${p.nombre} ya costaba ${pesos(precio)}.`))
    if (ok) setPrecios((x) => { const { [p.producto_id]: _quitado, ...resto } = x; return resto })
  }

  const publicar = () => ejecutar(`publicar:${sucursal}:${estado?.revision?.numero ?? 0}:${motivo}`, '/cafeteria/catalogo/publicar',
    { sucursal_id: sucursal, motivo },
    (d) => (d.cambio ? `Carta publicada (revisión ${d.revision}). La web la muestra en unos segundos.` : `No había cambios: sigue la revisión ${d.revision}.`))

  /** Emitir y rotar no son idempotentes a propósito (el PIN no se guarda en claro): una llamada por clic. */
  async function emitir(m) {
    if (m.emitido && !window.confirm(`Esto invalida el QR y el PIN impresos de ${m.nombre}. ¿Emitir uno nuevo?`)) return
    setOcupado(true)
    setAviso({ tipo: '', texto: '' })
    try {
      const r = await api(`/cafeteria/mesas/${encodeURIComponent(m.mesa_id)}/qr`, { metodo: 'POST', cuerpo: { sucursal_id: sucursal, accion: 'emitir' } })
      if (r.estado === 200) {
        setQr({ ...r.datos, nombre: m.nombre })
        await cargar()
      } else {
        setAviso({ tipo: 'error', texto: r.estado === 503 ? 'El QR de mesa no está configurado en este servidor (MESA_QR_SECRET).' : mensajeError(r.estado, r.datos) })
      }
    } catch {
      setAviso({ tipo: 'error', texto: 'Sin conexión. Si no ves el QR, vuelve a emitirlo.' })
    } finally {
      setOcupado(false)
    }
  }

  async function canal(m, abrir) {
    const r = await api(`/cafeteria/mesas/${encodeURIComponent(m.mesa_id)}/qr`,
      { metodo: 'POST', cuerpo: { sucursal_id: sucursal, accion: abrir ? 'abrir' : 'cerrar' } }).catch(() => null)
    if (r && r.estado === 200) {
      setAviso({ tipo: 'ok', texto: `${m.nombre}: pedidos por QR ${abrir ? 'abiertos' : 'cerrados'}.` })
      await cargar()
    } else {
      setAviso({ tipo: 'error', texto: r ? mensajeError(r.estado, r.datos) : 'Sin conexión. Vuelve a intentarlo.' })
    }
  }

  const hayPrecioEscrito = Object.values(precios).some((v) => String(v).trim() !== '')
  return (
    <>
      <Barra titulo="Carta y QR" ambito={ambito} sucursal={sucursal} setSucursal={setSucursal} salir={salir} />
      <main className="pagina">
        {errorAmbito && <div className="aviso error" role="alert">{errorAmbito}</div>}
        {sinRed && <div className="aviso error" role="status">Sin conexión con el sistema. Lo que ves puede estar desactualizado.</div>}
        {aviso.texto && <div className={`aviso ${aviso.tipo}`} role={aviso.tipo === 'error' ? 'alert' : 'status'}>{aviso.texto}</div>}
        {ambito && !gestiona && <div className="aviso error" role="alert">Esta pantalla es de administración y gerencia.</div>}
        {gestiona && (
          <div className="bloque">
            <div className="pestanas" role="tablist">
              {[['carta', 'Carta y QR'], ['ciclo', 'Ciclo de vida'], ['comercial', 'Simulación y promociones']].map(([id, nombre]) => (
                <button key={id} role="tab" aria-selected={pestana === id} className={pestana === id ? 'primario' : ''}
                  onClick={() => { setPestana(id); setAviso({ tipo: '', texto: '' }) }}>{nombre}</button>
              ))}
            </div>
            {pestana === 'ciclo' && <CicloVida ejecutar={ejecutar} />}
            {pestana === 'comercial' && estado && (
              <ComercialCarta sucursal={sucursal} productos={estado.productos} esGerencia={cambiaPrecios} ejecutar={ejecutar} />
            )}
            {pestana === 'carta' && <>
            <section className="panel">
              <h2>Carta y precios</h2>
              <p className="chico">Un precio nuevo rige de inmediato en caja y cocina, solo en este local; las cuentas abiertas conservan el que tenían. El público lo ve cuando publicas la carta.</p>
              {estado && <p className={estado.pendientes ? 'alerta' : 'chico'}>{resumenPendiente(estado)}{estado.retirados ? ` (${estado.retirados} retirados de la carta de caja)` : ''}</p>}
              {estado && estado.revision && (
                <p className="chico">Última publicación: revisión {estado.revision.numero}, {estado.revision.publicada_en.slice(0, 16).replace('T', ' ')} UTC{estado.revision.motivo ? ` · ${estado.revision.motivo}` : ''}.</p>
              )}
              {!estado && !errorAmbito && <p className="chico">Cargando…</p>}
              {estado && (
                <table className="tabla">
                  <thead><tr><th>Producto</th><th>Estación</th><th>En caja</th><th>Público</th>{cambiaPrecios && <th>Nuevo precio</th>}</tr></thead>
                  <tbody>
                    {estado.productos.map((p) => (
                      <tr key={p.producto_id}>
                        <td>{p.nombre}</td>
                        <td>{nombreEstacion(p.estacion)}</td>
                        <td>{pesos(p.precio_clp)}</td>
                        <td className={p.pendiente ? 'alerta' : ''}>{p.precio_publicado_clp === null ? 'sin publicar' : pesos(p.precio_publicado_clp)}</td>
                        {cambiaPrecios && (
                          <td>
                            <div className="fila">
                              <input value={precios[p.producto_id] ?? ''} inputMode="numeric" placeholder="$" style={{ width: '7rem' }}
                                aria-label={`Nuevo precio de ${p.nombre}`}
                                onChange={(e) => setPrecios((x) => ({ ...x, [p.producto_id]: e.target.value }))} />
                              <button disabled={ocupado || precioDeTexto(precios[p.producto_id]) === null} onClick={() => guardarPrecio(p)}>Guardar</button>
                            </div>
                            {problemaPrecio(precios[p.producto_id]) && <div className="chico alerta">{problemaPrecio(precios[p.producto_id])}</div>}
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              {estado && estado.productos.length === 0 && <p className="chico">Este local no tiene productos en su carta.</p>}
              <div className="fila" style={{ marginTop: '.8rem' }}>
                <label style={{ flex: 1 }}>Motivo (queda en el registro)
                  <input value={motivo} onChange={(e) => setMotivo(e.target.value)} maxLength={200} placeholder="Ej.: alza del café" />
                </label>
                <button className="primario" disabled={ocupado || !estado || estado.productos.length === 0} onClick={publicar}>Publicar carta</button>
              </div>
              {hayPrecioEscrito && <p className="chico">Hay precios escritos sin guardar: se guardan de a uno con «Guardar».</p>}
            </section>

            <section className="panel">
              <h2>QR de mesas</h2>
              <p className="chico">Cada mesa tiene un QR firmado y un PIN de 4 dígitos. Emitir uno nuevo anula el anterior. El QR y el PIN se muestran una sola vez: imprímelos al emitir.</p>
              {qr && (
                <div className="panel" role="status" style={{ borderColor: 'var(--teal)' }}>
                  <h3>{qr.nombre}: QR nuevo</h3>
                  {qr.qr_svg
                    ? <img src={qr.qr_svg} alt={`Código QR de ${qr.nombre}`} width={200} height={200} />
                    : <p className="chico alerta">Este servidor no tiene configurada la dirección de la web (ORIGEN_LANDING), así que no se puede dibujar el QR. Código de la mesa: <code>{qr.token}</code></p>}
                  <p style={{ fontSize: '1.6rem', margin: '.4rem 0' }}>PIN <strong style={{ letterSpacing: '.2em' }}>{qr.pin}</strong></p>
                  <p className="chico">Vence el {new Date(qr.expira * 1000).toLocaleDateString('es-CL', { timeZone: 'America/Santiago' })}. No se podrá ver de nuevo.</p>
                  <div className="fila no-imprimir">
                    <button onClick={() => window.print()}>Imprimir</button>
                    <button onClick={() => setQr(null)}>Ya lo imprimí, ocultar</button>
                  </div>
                </div>
              )}
              {mesas && mesas.length === 0 && <p className="chico">Este local no tiene mesas.</p>}
              {mesas && mesas.length > 0 && (
                <table className="tabla">
                  <thead><tr><th>Mesa</th><th>Estado</th><th></th></tr></thead>
                  <tbody>
                    {mesas.map((m) => (
                      <tr key={m.mesa_id}>
                        <td>{m.nombre}</td>
                        <td className={m.bloqueada ? 'alerta' : ''}>{textoCanalQr(m)}</td>
                        <td className="fila">
                          <button className={m.emitido ? '' : 'primario'} disabled={ocupado} onClick={() => emitir(m)}>{m.emitido ? 'Emitir nuevo' : 'Emitir QR'}</button>
                          {m.emitido && <button disabled={ocupado} onClick={() => canal(m, m.canal === 'cerrado')}>{m.canal === 'cerrado' ? 'Abrir pedidos' : 'Cerrar pedidos'}</button>}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </section>
            </>}
          </div>
        )}
      </main>
    </>
  )
}
