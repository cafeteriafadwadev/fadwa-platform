'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api.js'
import { cantidad, cantidadPositiva, TIPO_BODEGA } from '../../lib/bodega.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/bodega'
const FECHA = new Intl.DateTimeFormat('es-CL', { dateStyle: 'short', timeStyle: 'short', timeZone: 'America/Santiago' })

// Registro de bodega (ADR-0012): lo que entra al recibir una compra y lo que cualquier trabajador saca para
// usar. No descuenta el inventario: eso ya lo hace cada venta con su receta.
export function RegistroBodega({ sucursal, roles, ejecutar }) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState('')
  const puede = (...lista) => lista.some((r) => roles.includes(r))

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const r = await api(`${BASE}/${sucursal}`)
      if (r.estado === 200) { setDatos(r.datos); setError('') } else setError(mensajeError(r.estado, r.datos))
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [sucursal])

  useEffect(() => { setDatos(null); cargar() }, [cargar])

  async function hacer(...args) {
    const ok = await ejecutar(...args)
    if (ok) await cargar()
    return ok
  }

  if (error && !datos) return <div className="aviso error" role="alert">{error}</div>
  if (!datos) return <p className="chico">Cargando…</p>
  const guardados = datos.insumos.filter((i) => i.guardado)
  return (
    <div className="bloque">
      {puede('caja', 'produccion', 'bodega', 'administracion', 'compras') && <Sacar sucursal={sucursal} insumos={guardados} hacer={hacer} />}
      <section className="panel">
        <h2>Lo que hay en bodega</h2>
        <p className="chico">Registro interno: muestra lo que entra y lo que se saca de bodega. No cambia el inventario total ni la lista de compras. Es la suma de entradas menos salidas anotadas. Lo que llega al registrar «Recibir mercadería» se suma solo.</p>
        {guardados.length === 0 && <p className="chico">No hay insumos que se guarden en bodega.</p>}
        {guardados.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Insumo</th><th>Queda</th></tr></thead>
            <tbody>
              {guardados.map((i) => (
                <tr key={i.insumo_id}>
                  <td>{i.nombre}</td>
                  <td>{cantidad(i.saldo, i.unidad)}
                    {Number(i.saldo) < 0 && <div className="aviso error chico">Se sacó más de lo anotado: falta un ingreso. Cuenten la bodega.</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      <section className="panel">
        <h2>Historial de bodega</h2>
        {datos.movimientos.length === 0 && <p className="chico">Todavía no hay movimientos.</p>}
        {datos.movimientos.length > 0 && (
          <table className="tabla">
            <thead><tr><th>Fecha</th><th>Qué pasó</th><th>Insumo</th><th>Cantidad</th><th>Quién</th></tr></thead>
            <tbody>
              {datos.movimientos.map((m) => (
                <tr key={m.id}>
                  <td>{FECHA.format(new Date(m.creado_en))}</td>
                  <td>{TIPO_BODEGA[m.tipo] || m.tipo}{m.nota && <div className="chico">{m.nota}</div>}</td>
                  <td>{m.nombre}</td>
                  <td>{Number(m.cantidad) > 0 ? '+' : ''}{cantidad(m.cantidad, m.unidad)}</td>
                  <td>{m.usuario}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {puede('bodega', 'administracion') && <ContarBodega sucursal={sucursal} insumos={guardados} hacer={hacer} />}
      {puede('administracion', 'gerencia') && <QueSeGuarda insumos={datos.insumos} hacer={hacer} />}
    </div>
  )
}

function ElegirInsumo({ insumos, valor, alCambiar }) {
  return (
    <label>Insumo
      <select value={valor} onChange={(e) => alCambiar(e.target.value)}>
        <option value="">Elegir…</option>
        {insumos.map((i) => <option key={i.insumo_id} value={i.insumo_id}>{i.nombre}</option>)}
      </select>
    </label>
  )
}

function Sacar({ sucursal, insumos, hacer }) {
  const [insumo, setInsumo] = useState('')
  const [cuanto, setCuanto] = useState('')
  const [medida, setMedida] = useState('envases')
  const [nota, setNota] = useState('')
  const [ocupado, setOcupado] = useState(false)
  const intento = useRef(crypto.randomUUID())
  const elegido = insumos.find((i) => i.insumo_id === insumo)
  const contenido = elegido ? Number(elegido.contenido_envase) : 1
  const n = cantidadPositiva(cuanto)

  async function sacar() {
    setOcupado(true)
    const cuerpo = { insumo_id: insumo, cantidad: n, en_envases: contenido !== 1 && medida === 'envases', nota: nota.trim() || null }
    const ok = await hacer(`salida:${intento.current}:${JSON.stringify(cuerpo)}`, `${BASE}/${sucursal}/salidas`, cuerpo,
      (d) => (Number(d.saldo) < 0
        ? { tipo: 'error', texto: `Anotado, pero según el registro no había tanto ${elegido.nombre}: falta anotar un ingreso. Avisa a quien lleva la bodega.` }
        : `Anotado: salieron ${cantidad(d.cantidad, elegido.unidad)} de ${elegido.nombre}. Quedan ${cantidad(d.saldo, elegido.unidad)}.`))
    if (ok) { intento.current = crypto.randomUUID(); setInsumo(''); setCuanto(''); setNota('') }
    setOcupado(false)
  }

  return (
    <section className="panel">
      <h2>Sacar de bodega</h2>
      <p className="chico">Anota aquí lo que sacas para usar. Queda con tu nombre y la hora.</p>
      <div className="campos">
        <ElegirInsumo insumos={insumos} valor={insumo} alCambiar={setInsumo} />
        <label>Cuánto sacas<input inputMode="decimal" value={cuanto} onChange={(e) => setCuanto(e.target.value)} /></label>
        {elegido && contenido !== 1 && (
          <label>Medida
            <select value={medida} onChange={(e) => setMedida(e.target.value)}>
              <option value="envases">Envases de {cantidad(contenido, elegido.unidad)}</option>
              <option value="unidad">{cantidad(1, elegido.unidad).replace(/^1 /, '')} sueltos</option>
            </select>
          </label>
        )}
        <label>Nota (opcional)<input maxLength={300} value={nota} onChange={(e) => setNota(e.target.value)} /></label>
        <button className="primario" disabled={ocupado || !elegido || n === null} onClick={sacar}>Anotar salida</button>
      </div>
      {elegido && <p className="chico">Quedan {cantidad(elegido.saldo, elegido.unidad)}.</p>}
    </section>
  )
}

function ContarBodega({ sucursal, insumos, hacer }) {
  const [insumo, setInsumo] = useState('')
  const [hay, setHay] = useState('')
  const [nota, setNota] = useState('conteo de bodega')
  const [ocupado, setOcupado] = useState(false)
  const intento = useRef(crypto.randomUUID())
  const elegido = insumos.find((i) => i.insumo_id === insumo)
  const n = hay.trim() === '0' ? 0 : cantidadPositiva(hay)

  async function contar() {
    setOcupado(true)
    const cuerpo = { insumo_id: insumo, hay: n, nota: nota.trim() }
    const ok = await hacer(`conteo-bodega:${intento.current}:${JSON.stringify(cuerpo)}`, `${BASE}/${sucursal}/conteos`, cuerpo,
      (d) => `Registrado: hay ${cantidad(d.saldo, elegido.unidad)} de ${elegido.nombre}.`)
    if (ok) { intento.current = crypto.randomUUID(); setInsumo(''); setHay('') }
    setOcupado(false)
  }

  return (
    <section className="panel">
      <h2>Corregir con un conteo</h2>
      <p className="chico">Para cargar lo que ya hay en bodega al empezar, o cuando lo contado no coincide con el registro.</p>
      <div className="campos">
        <ElegirInsumo insumos={insumos} valor={insumo} alCambiar={setInsumo} />
        <label>Lo que realmente hay{elegido ? ` (${cantidad(1, elegido.unidad).replace(/^1 /, '')})` : ''}<input inputMode="decimal" value={hay} onChange={(e) => setHay(e.target.value)} /></label>
        <label>Motivo<input maxLength={300} value={nota} onChange={(e) => setNota(e.target.value)} /></label>
        <button disabled={ocupado || !elegido || n === null || !nota.trim()} onClick={contar}>Guardar conteo</button>
      </div>
    </section>
  )
}

function QueSeGuarda({ insumos, hacer }) {
  return (
    <section className="panel">
      <h2>Qué se guarda en bodega</h2>
      <p className="chico">Deja marcado lo envasado. Desmarca frutas, verduras y masa de fajitas: no aparecerán en este registro.</p>
      <div className="campos">
        {insumos.map((i) => (
          <label key={i.insumo_id} className="fila">
            <input type="checkbox" style={{ width: 'auto' }} checked={i.guardado}
              onChange={() => hacer(`guardado:${crypto.randomUUID()}`, `${BASE}/insumos/${i.insumo_id}/guardado`, { guardado: !i.guardado },
                i.guardado ? `${i.nombre} ya no se lleva en bodega.` : `${i.nombre} se lleva en bodega.`)} />
            {i.nombre}
          </label>
        ))}
      </div>
    </section>
  )
}
