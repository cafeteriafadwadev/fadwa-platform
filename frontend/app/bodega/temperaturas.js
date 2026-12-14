'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { TIPOS_TEMPERATURA, periodoInicial, rangoTemperatura } from '../../lib/bodega.js'

const BASE = '/cafeteria/abastecimiento'
const num = (v) => Number(String(v).replace(',', '.'))

// Registro sanitario de temperaturas: toda lectura queda guardada con fecha, hora, equipo y
// responsable; no se edita ni se borra. Un error se corrige con otra lectura enlazada y su
// motivo. El período se puede imprimir o descargar como planilla para una fiscalización.
export function Temperaturas({ sucursal, nombreSucursal, ejecutar }) {
  const [f, setF] = useState({ tipo: 'refrigerado', equipo: '', temperatura_c: '', minimo_c: '0', maximo_c: '5', temporada: 'verano', alimento: '', accion_correctiva: '' })
  const intento = useRef(crypto.randomUUID())
  const [periodo, setPeriodo] = useState(periodoInicial)
  const [historial, setHistorial] = useState(null)
  const [errorHistorial, setErrorHistorial] = useState('')
  const [corrigiendo, setCorrigiendo] = useState(null)

  const fuera = f.temperatura_c !== '' && (num(f.temperatura_c) < num(f.minimo_c) || num(f.temperatura_c) > num(f.maximo_c))
  const valido = f.equipo.trim() && f.temperatura_c !== '' && [f.temperatura_c, f.minimo_c, f.maximo_c].every((v) => Number.isFinite(num(v)))
  const consulta = `desde=${periodo.desde}&hasta=${periodo.hasta}`

  const cargar = useCallback(async () => {
    if (!sucursal || !periodo.desde || !periodo.hasta) return
    try {
      const r = await api(`${BASE}/${sucursal}/temperaturas?${consulta}`)
      if (r.estado === 200) { setHistorial(r.datos); setErrorHistorial('') } else setErrorHistorial(typeof r.datos.detail === 'string' ? r.datos.detail : (r.datos.detail && r.datos.detail.detalle) || 'No se pudo leer el registro.')
    } catch {
      setErrorHistorial('Sin conexión: no se pudo leer el registro.')
    }
  }, [sucursal, consulta, periodo.desde, periodo.hasta])

  useEffect(() => { cargar() }, [cargar])

  async function registrar() {
    const ok = await ejecutar(`temperatura:${intento.current}`, `${BASE}/${sucursal}/temperaturas`,
      { equipo: f.equipo, temporada: f.temporada, temperatura_c: num(f.temperatura_c), minimo_c: num(f.minimo_c), maximo_c: num(f.maximo_c),
        alimento: f.alimento || null, accion_correctiva: f.accion_correctiva || null },
      (d) => (d.excepcion_abierta ? { tipo: 'error', texto: 'Temperatura fuera de rango registrada SIN acción correctiva: queda como alerta abierta para administración.' }
        : d.fuera_de_rango ? 'Temperatura fuera de rango registrada con su acción correctiva.' : 'Temperatura registrada.'))
    if (ok) { intento.current = crypto.randomUUID(); setF((x) => ({ ...x, temperatura_c: '', accion_correctiva: '' })); cargar() }
  }

  const campo = (k, nombre, extra = {}) => (
    <label>{nombre}<input value={f[k]} onChange={(e) => setF((x) => ({ ...x, [k]: e.target.value }))} {...extra} /></label>
  )
  return (
    <>
      <section className="panel bloque no-imprimir">
        <h2>Anotar temperatura</h2>
        <div className="campos">
          <label>Tipo de alimento
            <select value={f.tipo} onChange={(e) => { const tipo = e.target.value; setF((x) => ({ ...x, tipo, ...(rangoTemperatura(tipo) || {}) })) }}>
              {TIPOS_TEMPERATURA.map((t) => <option key={t.id} value={t.id}>{t.nombre} ({t.minimo} a {t.maximo} °C)</option>)}
              <option value="otro">Otro: escribe el mínimo y el máximo</option>
            </select>
          </label>
          {campo('equipo', 'Equipo (ej. refrigerador 1)')}
          {campo('temperatura_c', 'Temperatura °C', { inputMode: 'decimal' })}
          {campo('minimo_c', 'Mínimo °C', { inputMode: 'decimal' })}
          {campo('maximo_c', 'Máximo °C', { inputMode: 'decimal' })}
          <label>Temporada
            <select value={f.temporada} onChange={(e) => setF((x) => ({ ...x, temporada: e.target.value }))}>
              <option value="verano">Verano</option>
              <option value="invierno">Invierno</option>
            </select>
          </label>
          {campo('alimento', 'Alimento (opcional)')}
          {campo('accion_correctiva', 'Acción correctiva')}
          <button className="primario" disabled={!valido} onClick={registrar}>Registrar</button>
        </div>
        <p className="chico">Rangos de cada tipo según el Reglamento Sanitario de los Alimentos, confirmados por Gerencia el 14-12-2026. Con «Otro» se escribe el rango a mano.</p>
        {fuera && <p className="alerta">Fuera de rango: anota la acción correctiva (por ejemplo, mover los productos a otro equipo).</p>}
      </section>

      <section className="panel bloque imprimible">
        <div className="fila no-imprimir">
          <h2 style={{ flex: 1 }}>Registro de temperaturas</h2>
          <label>Desde<input type="date" value={periodo.desde} onChange={(e) => setPeriodo((p) => ({ ...p, desde: e.target.value }))} /></label>
          <label>Hasta<input type="date" value={periodo.hasta} onChange={(e) => setPeriodo((p) => ({ ...p, hasta: e.target.value }))} /></label>
          <button onClick={() => window.print()} disabled={!historial || !historial.length}>Imprimir</button>
          <a className="enlace" href={urlApi(`${BASE}/${sucursal}/temperaturas.csv?${consulta}`)} download>Descargar planilla</a>
        </div>
        <div className="solo-imprimir">
          <h2>Registro de temperaturas · {nombreSucursal || sucursal}</h2>
          <p>Período: {periodo.desde} a {periodo.hasta}. Las lecturas no se modifican; una corrección aparece como un registro nuevo con su motivo.</p>
        </div>
        <p className="chico no-imprimir">Se guardan todas las lecturas, dentro o fuera de rango. Ninguna se puede editar ni borrar: si hubo un error, se corrige con una lectura nueva que explica el motivo y deja visible la original.</p>
        {errorHistorial && <div className="aviso error no-imprimir">{errorHistorial}</div>}
        {historial && historial.length === 0 && <p className="chico">Sin lecturas en el período.</p>}
        {historial && historial.length > 0 && (
          <table className="tabla">
            <thead>
              <tr><th>Fecha</th><th>Hora</th><th>Equipo</th><th>°C</th><th>Rango</th><th>Acción correctiva</th><th>Responsable</th><th className="no-imprimir" /></tr>
            </thead>
            <tbody>
              {historial.map((r) => (
                <tr key={r.registro_id}>
                  <td>{r.fecha}</td>
                  <td>{r.hora}</td>
                  <td>{r.equipo}{r.alimento && <div className="chico">{r.alimento}</div>}</td>
                  <td className={r.fuera_de_rango ? 'alerta' : ''} style={r.corregido_por ? { textDecoration: 'line-through' } : undefined}>
                    {Number(r.temperatura_c)}
                  </td>
                  <td>{Number(r.minimo_c)} a {Number(r.maximo_c)}</td>
                  <td>
                    {r.accion_correctiva || (r.excepcion_abierta ? <span className="alerta">Sin acción (alerta abierta)</span> : '—')}
                    {r.corrige_a && <div className="chico">Corrige una lectura anterior: {r.motivo_correccion}</div>}
                    {r.corregido_por && <div className="chico">Corregida por una lectura posterior</div>}
                  </td>
                  <td>{r.responsable}</td>
                  <td className="no-imprimir">
                    {!r.corregido_por && <button onClick={() => setCorrigiendo(r)}>Corregir</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {corrigiendo && (
          <Correccion lectura={corrigiendo} onCancelar={() => setCorrigiendo(null)}
            onCorregir={async (cuerpo) => {
              const ok = await ejecutar(`correccion-temperatura:${corrigiendo.registro_id}`,
                `${BASE}/temperaturas/${corrigiendo.registro_id}/correccion`, cuerpo,
                'Corrección registrada. La lectura original sigue visible en el registro.')
              if (ok) { setCorrigiendo(null); cargar() }
            }} />
        )}
      </section>
    </>
  )
}

function Correccion({ lectura, onCorregir, onCancelar }) {
  const [t, setT] = useState(String(Number(lectura.temperatura_c)))
  const [motivo, setMotivo] = useState('')
  const [accionC, setAccionC] = useState(lectura.accion_correctiva || '')
  const valido = Number.isFinite(num(t)) && t !== '' && motivo.trim()
  return (
    <div className="panel bloque no-imprimir" style={{ borderColor: 'var(--gold)' }}>
      <h3>Corregir lectura de {lectura.equipo} ({lectura.fecha} {lectura.hora})</h3>
      <div className="campos">
        <label>Temperatura correcta °C<input inputMode="decimal" value={t} onChange={(e) => setT(e.target.value)} /></label>
        <label>Motivo de la corrección<input value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="ej. se digitó mal" /></label>
        <label>Acción correctiva<input value={accionC} onChange={(e) => setAccionC(e.target.value)} /></label>
        <button className="primario" disabled={!valido}
          onClick={() => onCorregir({ temperatura_c: num(t), motivo: motivo.trim(), accion_correctiva: accionC.trim() || null })}>
          Guardar corrección
        </button>
        <button onClick={onCancelar}>Cancelar</button>
      </div>
    </div>
  )
}
