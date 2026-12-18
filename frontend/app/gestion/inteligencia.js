'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { pesos } from '../../lib/formato.js'
import { etiquetaDisponibilidad } from '../../lib/gestion.js'

const BASE = '/cafeteria/inteligencia'

// RF-075 / RF-053 (SDD-12 CA-12.01 y D-14): inteligencia comercial interna y estadísticas sin descuentos ni devoluciones.
export function PanelInteligencia({ sucursal }) {
  const hoy = new Date().toLocaleDateString('sv-SE', { timeZone: 'America/Santiago' })
  const [desde, setDesde] = useState(hoy)
  const [hasta, setHasta] = useState(hoy)
  const [canal, setCanal] = useState('')
  const [agrupar, setAgrupar] = useState('dia')
  const [comercial, setComercial] = useState(null)
  const [d14, setD14] = useState(null)

  const cargar = useCallback(async () => {
    if (!sucursal) return
    const q1 = new URLSearchParams({ desde, hasta, ...(canal ? { canal } : {}) })
    const q2 = new URLSearchParams({ desde, hasta, agrupar_por: agrupar })
    const [r1, r2] = await Promise.all([
      api(`${BASE}/sucursales/${sucursal}/comercial?${q1}`).catch(() => null),
      api(`${BASE}/sucursales/${sucursal}/estadisticas?${q2}`).catch(() => null),
    ])
    if (r1 && r1.estado === 200) setComercial(r1.datos)
    if (r2 && r2.estado === 200) setD14(r2.datos)
  }, [sucursal, desde, hasta, canal, agrupar])

  useEffect(() => { cargar() }, [cargar])

  const csvHref = urlApi(`${BASE}/sucursales/${sucursal}/exportar.csv?${new URLSearchParams({ desde, hasta, ...(canal ? { canal } : {}) })}`)

  return (
    <div className="bloque">
      <section className="panel bloque">
        <h2>Ventas, márgenes y disponibilidad (SDD-12 · RF-075 / RF-053)</h2>
        <p className="chico">
          Precios y costos históricos congelados al momento de cada venta. La cobranza diferida de crédito se muestra aparte y
          nunca se suma como venta nueva.
        </p>
        <div className="campos">
          <label>Desde<input type="date" value={desde} onChange={(e) => setDesde(e.target.value)} /></label>
          <label>Hasta<input type="date" value={hasta} onChange={(e) => setHasta(e.target.value)} /></label>
          <label>Canal
            <select value={canal} onChange={(e) => setCanal(e.target.value)}>
              <option value="">Todos (excl. crédito)</option>
              <option value="pos">POS caja</option>
              <option value="qr_publico">QR / Web</option>
              <option value="virtual">Cuenta virtual</option>
              <option value="credito">Crédito empresarial</option>
            </select>
          </label>
          <div className="fila">
            <button className="primario" onClick={cargar}>Actualizar</button>
            <a className="boton" href={csvHref} download={`inteligencia_${sucursal}_${desde}_${hasta}.csv`}>Descargar CSV</a>
          </div>
        </div>

        {comercial && (
          <>
            <p>
              Ventas netas <strong>{pesos(comercial.totales.ventas_netas_clp)}</strong> ({comercial.totales.unidades_netas} u)
              {' '}· Devoluciones <strong>{pesos(comercial.totales.devoluciones_clp)}</strong> ({comercial.totales.unidades_devueltas} u)
              {' '}· Margen ref. <strong>{comercial.totales.margen_contribucion_ref_clp === null ? 'parcial' : pesos(comercial.totales.margen_contribucion_ref_clp)}</strong>
              {' '}· Cobranza diferida (aparte) <strong>{pesos(comercial.totales.cobranza_diferida_clp)}</strong>
              {' '}· Merma <strong>{comercial.totales.merma_unidades}</strong>
            </p>
            <p className="chico">
              Cobertura de costos: {comercial.metadatos.cobertura_costo_pct}% · Denominador: {comercial.metadatos.denominador}
              {comercial.metadatos.datos_faltantes.length > 0 && (
                <span className="alerta"> · Faltantes: {comercial.metadatos.datos_faltantes.join(', ')}</span>
              )}
            </p>
            <table className="tabla">
              <thead>
                <tr><th>#</th><th>Producto</th><th>Netas (u / $)</th><th>Costo / Margen</th><th>Rotación/día</th><th>Disponibilidad</th></tr>
              </thead>
              <tbody>
                {comercial.ranking.map((r) => (
                  <tr key={r.producto_id}>
                    <td>{r.posicion}</td>
                    <td><strong>{r.nombre}</strong><div className="chico">{r.estacion} · brutas {r.unidades_brutas} / dev. {r.unidades_devueltas}</div></td>
                    <td>{r.unidades_netas} u · {pesos(r.ventas_netas_clp)}</td>
                    <td className="chico">
                      {r.costo_historico_clp === null ? 'sin costo' : `${pesos(r.costo_historico_clp)} / ${pesos(r.margen_contribucion_ref_clp)} (${r.margen_contribucion_pct}%)`}
                    </td>
                    <td>{r.rotacion_diaria}</td>
                    <td className={r.disponibilidad === 'quiebre_stock' ? 'alerta' : ''}>
                      {etiquetaDisponibilidad(r.disponibilidad)}
                      {r.insumos_sin_stock?.length > 0 && <div className="chico">Sin stock: {r.insumos_sin_stock.join(', ')}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>

      <section className="panel bloque">
        <h3>Estadísticas D-14 (sin descuentos ni devoluciones)</h3>
        <div className="campos">
          <label>Agrupar por
            <select value={agrupar} onChange={(e) => setAgrupar(e.target.value)}>
              <option value="dia">Día</option>
              <option value="semana">Semana</option>
              <option value="mes">Mes</option>
              <option value="hora">Hora (Chile)</option>
              <option value="tipo">Tipo / estación</option>
            </select>
          </label>
        </div>
        {d14 && (
          <>
            <p className="chico">
              Total bruto D-14: <strong>{d14.totales.unidades} unidades · {pesos(d14.totales.ventas_clp)}</strong> (regla: {d14.regla_d14})
            </p>
            {d14.series.length > 0 ? (
              <table className="tabla">
                <thead><tr><th>Período / tipo</th><th>Unidades</th><th>Ventas brutas CLP</th></tr></thead>
                <tbody>
                  {d14.series.map((s) => (
                    <tr key={s.clave}><td>{s.clave}</td><td>{s.unidades}</td><td>{pesos(s.ventas_clp)}</td></tr>
                  ))}
                </tbody>
              </table>
            ) : <p className="chico">Sin ventas liquidadas en el período seleccionado.</p>}
          </>
        )}
      </section>
    </div>
  )
}
