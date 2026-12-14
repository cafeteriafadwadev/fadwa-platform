'use client'

import { useCallback, useEffect, useState } from 'react'
import { api, urlApi } from '../../lib/api.js'
import { fechaChile, pesos } from '../../lib/formato.js'
import { precioVisible } from '../../lib/bodega.js'
import { mensajeError } from '../../lib/mensajes.js'

const BASE = '/cafeteria/abastecimiento'
const ESTADO = { agotado: 'Agotado', bajo_minimo: 'En su mínimo o menos', justo: 'Justo: quedará en su mínimo al cerrar las cuentas abiertas', semana: 'No alcanza para lo que se usa en una semana' }
const verMercado = (m, unidad) => { const p = precioVisible(m.neto_por_unidad, unidad); return p ? `${pesos(p.valor)} / ${p.unidad}` : '—' }
const cifra = (v) => (v === null || v === undefined ? '—' : Number(v).toLocaleString('es-CL', { maximumFractionDigits: 2 }))

// Lista de compras de la semana (RF-030, ADR-0014): sale del inventario total (bodega más cocina) y se guarda los lunes.
// Lo que falta en la cocina pero está en la bodega se trae, no se compra (INV, ADR-0015).
// Es informativa: lo que se pide se autoriza en «Compra sugerida».
export function ListaSemanal({ sucursal, prepara, ejecutar }) {
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState('')
  const [verAhora, setVerAhora] = useState(false)

  const cargar = useCallback(async () => {
    if (!sucursal) return
    try {
      const r = await api(`${BASE}/${sucursal}/lista-semanal`)
      if (r.estado === 200) { setDatos(r.datos); setError('') } else setError(mensajeError(r.estado, r.datos))
    } catch {
      setError('Sin conexión con el sistema.')
    }
  }, [sucursal])

  useEffect(() => { cargar() }, [cargar])

  async function preparar() {
    await ejecutar(`lista-semanal:${sucursal}:${datos.semana}`, `${BASE}/${sucursal}/lista-semanal`, {}, 'Lista de la semana preparada.')
    await cargar()
  }

  if (error) return <div className="aviso error" role="alert">{error}</div>
  if (!datos) return null
  const g = datos.guardada
  const lista = g && !verAhora ? g : datos.ahora
  return (
    <section className="panel bloque">
      <h2>Lista de compras de la semana</h2>
      <p className="chico">{g ? `Preparada por ${g.preparada_por || '—'} el ${fechaChile(g.preparada_en)}.`
        : 'Se prepara los lunes. La de esta semana todavía no está preparada: abajo ves lo que falta en este momento.'}</p>
      {lista.cuentas_abiertas > 0 && <p className="chico">{lista.cuentas_abiertas === 1 ? 'Hay 1 cuenta abierta con productos que todavía no se descuentan' : `Hay ${lista.cuentas_abiertas} cuentas abiertas con productos que todavía no se descuentan`} del inventario.</p>}
      {lista.lineas.length === 0 && <p className="chico">No falta nada.</p>}
      {lista.lineas.length > 0 && (
        <table className="tabla">
          <thead><tr><th>Insumo</th><th>Queda en total</th><th>Bodega / cocina</th><th>Uso por semana</th><th>En cuentas abiertas</th><th>Mínimo / ideal</th><th>Ya pedido</th><th>Sugerido</th><th>Más barato en Chillán</th></tr></thead>
          <tbody>
            {lista.lineas.map((l) => (
              <tr key={l.insumo_id}>
                <td>{l.nombre}<div className={`chico ${l.estado === 'agotado' ? 'alerta' : ''}`}>{ESTADO[l.estado]}</div>
                  {l.minimo === null && <div className="chico">Sin mínimo configurado</div>}</td>
                <td>{cifra(l.disponible)} {l.unidad}</td>
                <td>{l.en_bodega === undefined ? '—' : `${cifra(l.en_bodega)} / ${cifra(l.en_cocina)}`}</td>
                <td>{Number(l.consumo_semanal) ? cifra(l.consumo_semanal) : '—'}</td>
                <td>{Number(l.en_cuentas_abiertas) ? cifra(l.en_cuentas_abiertas) : '—'}</td>
                <td>{cifra(l.minimo)} / {cifra(l.objetivo)}</td>
                <td>{Number(l.en_camino) ? cifra(l.en_camino) : '—'}</td>
                <td>{cifra(l.sugerido)}</td>
                <td>{l.mercado ? <>{verMercado(l.mercado, l.unidad)}<div className="chico">{l.mercado.comercio}</div>
                  {l.mercado.por_actualizar && <div className="chico alerta">Actualizar precio</div>}</> : <span className="chico">Sin precio: anótalo en «Precios»</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {(lista.traslados || []).length > 0 && (
        <>
          <h3>Traer de la bodega (no comprar)</h3>
          <p className="chico">En la cocina falta, pero hay guardado. Anótalo en «Bodega y traslados» cuando lo lleves.</p>
          <table className="tabla">
            <thead><tr><th>Insumo</th><th>En cocina</th><th>En bodega</th><th>Traer</th></tr></thead>
            <tbody>
              {lista.traslados.map((t) => (
                <tr key={t.insumo_id}><td>{t.nombre}</td><td>{cifra(t.en_cocina)} {t.unidad}</td><td>{cifra(t.en_bodega)} {t.unidad}</td><td>{cifra(t.cantidad)} {t.unidad}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
      <div className="fila">
        {!g && prepara && <button className="primario" disabled={!!datos.impedimento} onClick={preparar}>Preparar la lista de esta semana</button>}
        {g && <button onClick={() => setVerAhora((v) => !v)}>{verAhora ? 'Ver la lista guardada' : 'Ver cómo está ahora'}</button>}
        <a className="enlace" href={urlApi(`${BASE}/${sucursal}/lista-compras.csv`)} download>Descargar para Excel</a>
      </div>
      {!g && prepara && datos.impedimento && <p className="chico">Todavía no se puede preparar: {datos.impedimento}.</p>}
      {lista.lineas.some((l) => l.sugerido !== null) && <p className="chico">Para pedir lo sugerido, ve a «Pedir compra».</p>}
      {lista.lineas.some((l) => !l.mercado || l.mercado.por_actualizar) && <p className="chico">Antes de comprar, actualiza en «Precios» los precios de mercado marcados (sin IVA, Chillán).</p>}
    </section>
  )
}
